"""M8 policy decisions, approvals, dry-run controls and tamper-evident audit."""
from __future__ import annotations

import hashlib
import json
import uuid
import math
from pathlib import Path
from datetime import timedelta, timezone
from typing import Any

from sqlalchemy import select, text

from assistant.db.models import ApprovalRequestRow, AuditRecordRow, PolicyRuleRow, NoteRow, TaskRow, MemoryFactRow, utc_now
from assistant.errors import AccessDeniedError, AssistantError, ConflictError, NotFoundError
from assistant.safety_context import actor as current_actor, approval_id as current_approval


class SafetyControlService:
    def __init__(self, sessions: Any) -> None:
        self._sessions = sessions

    @staticmethod
    def _aware(value: Any) -> Any:
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value

    async def _audit(self, session: Any, actor: str, action: str, decision: str, payload: dict[str, Any]) -> dict[str, Any]:
        # Retain decision metadata, never document bodies, prompts, tokens or private values.
        payload = {"fields": sorted(payload), **{k: payload[k] for k in ("would_decide", "dry_run", "scope", "counts") if k in payload}}
        previous = (await session.execute(select(AuditRecordRow).order_by(AuditRecordRow.sequence.desc()).limit(1))).scalar_one_or_none()
        sequence = (previous.sequence + 1) if previous else 1
        previous_hash = previous.record_hash if previous else ""
        body = {"sequence": sequence, "actor": actor, "action": action, "decision": decision, "payload": payload, "previous_hash": previous_hash}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
        row = AuditRecordRow(id=str(uuid.uuid4()), sequence=sequence, actor=actor, action=action,
            decision=decision, payload_json=json.dumps(payload, sort_keys=True), previous_hash=previous_hash, record_hash=digest)
        session.add(row)
        return {"id": row.id, "sequence": sequence, "record_hash": digest}

    async def decide(self, *, actor: str, action: str, payload: dict[str, Any] | None = None,
                     dry_run: bool = False, approval_id: str | None = None) -> dict[str, Any]:
        payload = json.loads(json.dumps(payload or {}, sort_keys=True, default=str, allow_nan=False))
        async with self._sessions() as session:
            await session.execute(text("BEGIN IMMEDIATE"))
            rules = (await session.execute(select(PolicyRuleRow).where(
                PolicyRuleRow.is_active.is_(True), PolicyRuleRow.actor.in_([actor, "*"]),
                PolicyRuleRow.action.in_([action, "*"])))).scalars().all()
            rules.sort(key=lambda r: ({"deny": 3, "ask": 2, "allow": 1}[r.effect], r.created_at, r.id), reverse=True)
            rule = rules[0] if rules else None
            effect = rule.effect if rule else "allow"
            for matched in rules:
                scope = json.loads(matched.scope_json)
                folder = payload.get("folder") or payload.get("path")
                if scope.get("folder_prefix"):
                    root = Path(scope["folder_prefix"]).expanduser().resolve()
                    if not folder or not Path(folder).expanduser().resolve().is_relative_to(root):
                        effect = "deny"
                if scope.get("max_spend_usd") is not None:
                    spend = payload.get("spend_usd")
                    if not isinstance(spend, (int, float)) or isinstance(spend, bool) or not math.isfinite(spend) or spend < 0 or spend > scope["max_spend_usd"]:
                        effect = "deny"
            would_decide = effect
            persistent = (await session.execute(text("SELECT value FROM safety_state WHERE key='dry_run'"))).scalar_one_or_none()
            if dry_run or persistent == "true":
                audit = await self._audit(session, actor, action, "dry_run", {"would_decide": effect})
                await session.commit()
                return {"decision": "dry_run", "would_decide": would_decide, "audit": audit}
            if approval_id:
                approval = await session.get(ApprovalRequestRow, approval_id)
                if approval is None or approval.status != "approved" or approval.actor != actor or approval.action != action or json.loads(approval.payload_json) != payload:
                    raise ConflictError("Approval is unavailable or does not match this exact action.")
                if self._aware(approval.expires_at) <= utc_now():
                    approval.status = "denied"
                    approval.decision_reason = "expired"
                    await self._audit(session, actor, action, "expired_denial", {})
                    await session.commit()
                    effect = "deny"
                elif effect != "deny":
                    approval.status = "consumed"
                    effect = "allow"
            if effect == "deny":
                audit = await self._audit(session, actor, action, "denied", payload)
                await session.commit()
                raise AccessDeniedError((rule.reason if rule else "") or "Policy denied this action.", details={"audit_id": audit["id"]})
            if effect == "ask":
                approval = ApprovalRequestRow(id=str(uuid.uuid4()), actor=actor, action=action,
                    payload_json=json.dumps(payload, sort_keys=True), expires_at=utc_now() + timedelta(minutes=15))
                session.add(approval)
                audit = await self._audit(session, actor, action, "approval_required", payload)
                await session.commit()
                return {"decision": "approval_required", "approval_id": approval.id, "expires_at": approval.expires_at.isoformat(), "audit": audit}
            audit = await self._audit(session, actor, action, effect, payload)
            await session.commit()
            return {"decision": effect, "audit": audit}

    async def set_rule(self, *, actor: str, action: str, effect: str, scope: dict[str, Any] | None = None, reason: str = "") -> dict[str, Any]:
        if effect not in {"allow", "ask", "deny"}:
            raise ValueError("Effect must be allow, ask or deny.")
        scope = scope or {}
        if set(scope) - {"folder_prefix", "max_spend_usd"}:
            raise ValueError("Unsupported policy scope.")
        if "folder_prefix" in scope:
            if not isinstance(scope["folder_prefix"], str) or not scope["folder_prefix"].strip():
                raise ValueError("Folder prefix must be a nonempty path.")
            scope["folder_prefix"] = str(Path(scope["folder_prefix"]).expanduser().resolve())
        if "max_spend_usd" in scope:
            amount = scope["max_spend_usd"]
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount) or amount < 0:
                raise ValueError("Maximum spend must be finite and nonnegative.")
        async with self._sessions() as session:
            row = PolicyRuleRow(id=str(uuid.uuid4()), actor=actor, action=action, effect=effect,
                scope_json=json.dumps(scope or {}, sort_keys=True), reason=reason)
            session.add(row); await session.commit()
            return {"id": row.id, "actor": actor, "action": action, "effect": effect, "scope": scope or {}, "reason": reason}

    async def decide_approval(self, approval_id: str, *, approved: bool, reason: str = "") -> dict[str, Any]:
        async with self._sessions() as session:
            await session.execute(text("BEGIN IMMEDIATE"))
            row = await session.get(ApprovalRequestRow, approval_id)
            if row is None: raise NotFoundError("approval", approval_id)
            if row.status != "pending": raise ConflictError("Approval is no longer pending.")
            if self._aware(row.expires_at) <= utc_now():
                row.status = "denied"; row.decided_at = utc_now(); row.decision_reason = "expired"
                await self._audit(session, row.actor, row.action, "expired_denial", json.loads(row.payload_json)); await session.commit()
                return {"id": approval_id, "status": "denied", "reason": "expired"}
            row.status = "approved" if approved else "denied"; row.decided_at = utc_now(); row.decision_reason = reason
            await self._audit(session, row.actor, row.action, row.status, json.loads(row.payload_json)); await session.commit()
            return {"id": approval_id, "status": row.status, "reason": reason}

    async def audit(self, *, limit: int = 100, offset: int = 0, query: str = "") -> dict[str, Any]:
        async with self._sessions() as session:
            rows = (await session.execute(select(AuditRecordRow).order_by(AuditRecordRow.sequence))).scalars().all()
        previous = ""; valid = True
        result = []
        for expected_sequence, row in enumerate(rows, 1):
            body = {"sequence": row.sequence, "actor": row.actor, "action": row.action, "decision": row.decision, "payload": json.loads(row.payload_json), "previous_hash": row.previous_hash}
            expected = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
            valid = valid and row.sequence == expected_sequence and row.previous_hash == previous and row.record_hash == expected
            previous = row.record_hash; result.append({"id": row.id, "sequence": row.sequence, "actor": row.actor, "action": row.action, "decision": row.decision, "payload": json.loads(row.payload_json), "record_hash": row.record_hash})
        filtered = [r for r in reversed(result) if query.casefold() in f"{r['actor']} {r['action']} {r['decision']}".casefold()]
        return {"valid": valid, "checked": len(rows), "total": len(filtered), "records": filtered[offset:offset+limit]}

    async def require(self, *, action: str, payload: dict[str, Any]) -> None:
        result = await self.decide(actor=current_actor.get(), action=action, payload=payload,
                                   approval_id=current_approval.get())
        if result["decision"] != "allow":
            raise AssistantError("Action was not executed.", code=result["decision"], status_code=409, details=result)
        if current_approval.get():
            current_approval.set(None)

    async def check(self, *, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = await self.decide(actor=current_actor.get(), action=action, payload=payload,
                                   approval_id=current_approval.get())
        if result["decision"] == "dry_run":
            return {"executed": False, **result}
        if result["decision"] == "approval_required":
            return {"executed": False, **result}
        if current_approval.get():
            current_approval.set(None)
        return {"executed": True, **result}

    async def mode(self, enabled: bool | None = None) -> dict[str, Any]:
        async with self._sessions() as session:
            if enabled is not None:
                await session.execute(text("BEGIN IMMEDIATE"))
                await session.execute(text("INSERT INTO safety_state(key,value) VALUES ('dry_run',:value) ON CONFLICT(key) DO UPDATE SET value=excluded.value"), {"value": json.dumps(enabled)})
                await self._audit(session, "user", "safety.mode", "changed", {"dry_run": enabled})
                await session.commit()
            value = (await session.execute(text("SELECT value FROM safety_state WHERE key='dry_run'"))).scalar_one_or_none()
            return {"dry_run": value == "true"}

    async def alerts(self, *, limit: int = 100) -> list[dict[str, Any]]:
        audit = await self.audit(limit=limit)
        return [row for row in audit["records"] if row["decision"] in {"denied", "approval_required", "expired_denial"}]

    async def export(self, *, scope: list[str]) -> dict[str, Any]:
        allowed = {"tasks", "notes", "memory"}
        if not scope or not set(scope) <= allowed:
            raise ValueError("Scope must contain one or more of tasks, notes or memory.")
        async with self._sessions() as session:
            await session.execute(text("BEGIN IMMEDIATE"))
            result: dict[str, Any] = {"scope": scope}
            if "tasks" in scope:
                result["tasks"] = [{"id": r.id, "title": r.title, "description": r.description, "status": r.status, "version": r.version} for r in (await session.execute(select(TaskRow))).scalars().all()]
            if "notes" in scope:
                result["notes"] = [{"id": r.id, "title": r.title, "content": r.content, "version": r.version, "deleted": r.deleted_at is not None} for r in (await session.execute(select(NoteRow))).scalars().all()]
            if "memory" in scope:
                result["memory"] = [{"id": r.id, "subject": r.subject, "fact_text": r.fact_text, "source": r.source, "version": r.version, "deleted": r.deleted_at is not None} for r in (await session.execute(select(MemoryFactRow))).scalars().all()]
            canonical = json.dumps(result, sort_keys=True, default=str)
            await self._audit(session, "user", "data.export", "previewed", {"scope": scope, "counts": {k: len(v) for k, v in result.items() if isinstance(v, list)}})
            await session.commit()
        result["confirmation_token"] = hashlib.sha256(canonical.encode()).hexdigest()[:32]
        return result

    async def erase(self, *, scope: list[str], confirmation_token: str | None = None) -> dict[str, Any]:
        allowed = {"tasks", "notes", "memory"}
        if not scope or not set(scope) <= allowed:
            raise ValueError("Scope must contain one or more of tasks, notes or memory.")
        async with self._sessions() as session:
            await session.execute(text("BEGIN IMMEDIATE"))
            snapshot: dict[str, list[dict[str, Any]]] = {}
            if "tasks" in scope:
                snapshot["tasks"] = [{"id": r.id, "title": r.title, "description": r.description, "status": r.status, "version": r.version} for r in (await session.execute(select(TaskRow))).scalars().all()]
            if "notes" in scope:
                snapshot["notes"] = [{"id": r.id, "title": r.title, "content": r.content, "version": r.version, "deleted": r.deleted_at is not None} for r in (await session.execute(select(NoteRow))).scalars().all()]
            if "memory" in scope:
                snapshot["memory"] = [{"id": r.id, "subject": r.subject, "fact_text": r.fact_text, "source": r.source, "version": r.version, "deleted": r.deleted_at is not None} for r in (await session.execute(select(MemoryFactRow))).scalars().all()]
            canonical = json.dumps({"scope": scope, **snapshot}, sort_keys=True, default=str)
            expected = hashlib.sha256(canonical.encode()).hexdigest()[:32]
            if confirmation_token != expected:
                await self._audit(session, "user", "data.erase", "previewed", {"scope": scope, "counts": {k: len(v) for k, v in snapshot.items()}})
                await session.commit()
                return {"preview": True, "scope": scope, "counts": {key: len(snapshot.get(key, [])) for key in scope}, "confirmation_token": expected}
            counts = {}
            if "tasks" in scope:
                rows = (await session.execute(select(TaskRow))).scalars().all(); counts["tasks"] = len(rows)
                for row in rows: await session.delete(row)
            if "notes" in scope:
                rows = (await session.execute(select(NoteRow))).scalars().all(); counts["notes"] = len(rows)
                for row in rows: await session.delete(row)
            if "memory" in scope:
                rows = (await session.execute(select(MemoryFactRow))).scalars().all(); counts["memory"] = len(rows)
                for row in rows: await session.delete(row)
            if "tasks" in scope:
                await session.execute(text("DELETE FROM record_history WHERE entity_type='task'"))
                await session.execute(text("DELETE FROM search_fts WHERE entity_type='task'"))
            if "notes" in scope:
                await session.execute(text("DELETE FROM record_history WHERE entity_type='note'"))
                await session.execute(text("DELETE FROM search_fts WHERE entity_type='note'"))
            if "memory" in scope:
                ids = [r["id"] for r in snapshot["memory"]]
                if ids:
                    from sqlalchemy import delete
                    await session.execute(delete(AuditRecordRow).where(AuditRecordRow.action == "memory:event"))
            await self._audit(session, "user", "data.erase", "executed", {"scope": scope, "counts": counts})
            await session.commit()
        return {"preview": False, "erased": counts}
