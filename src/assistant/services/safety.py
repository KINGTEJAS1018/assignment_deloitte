"""M8 policy decisions, approvals, dry-run controls and tamper-evident audit."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
import math
from pathlib import Path
from datetime import timedelta, timezone
from typing import Any

from sqlalchemy import select, text

from assistant.db.models import (
    ApprovalRequestRow,
    AuditRecordRow,
    MemoryFactRow,
    NoteRow,
    PolicyRuleRow,
    RedactionEventRow,
    TaskRow,
    utc_now,
)
from assistant.errors import AccessDeniedError, AssistantError, ConflictError, NotFoundError
from assistant.safety_context import actor as current_actor, approval_id as current_approval

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api_key", re.compile(r"\b(?:sk|pk|tok|api)[-_][A-Za-z0-9_-]{8,}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("card", re.compile(r"\b(?:\d{4}[- ]?){3}\d{4}\b")),
    ("phone", re.compile(r"(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\w)")),
)


def _mask_value(category: str, value: str) -> str:
    if len(value) <= 4:
        return f"[REDACTED:{category}]"
    return f"{value[:2]}***{value[-2:]}"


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
        scope = self._validate_rule(effect=effect, scope=scope)
        async with self._sessions() as session:
            row = PolicyRuleRow(id=str(uuid.uuid4()), actor=actor, action=action, effect=effect,
                scope_json=json.dumps(scope, sort_keys=True), reason=reason)
            session.add(row); await session.commit()
            return self._rule_dict(row)

    @staticmethod
    def _validate_rule(*, effect: str, scope: dict[str, Any] | None) -> dict[str, Any]:
        if effect not in {"allow", "ask", "deny"}:
            raise ValueError("Effect must be allow, ask or deny.")
        cleaned = dict(scope or {})
        if set(cleaned) - {"folder_prefix", "max_spend_usd"}:
            raise ValueError("Unsupported policy scope.")
        if "folder_prefix" in cleaned:
            if not isinstance(cleaned["folder_prefix"], str) or not cleaned["folder_prefix"].strip():
                raise ValueError("Folder prefix must be a nonempty path.")
            cleaned["folder_prefix"] = str(Path(cleaned["folder_prefix"]).expanduser().resolve())
        if "max_spend_usd" in cleaned:
            amount = cleaned["max_spend_usd"]
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount) or amount < 0:
                raise ValueError("Maximum spend must be finite and nonnegative.")
        return cleaned

    @staticmethod
    def _rule_dict(row: PolicyRuleRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "actor": row.actor,
            "action": row.action,
            "effect": row.effect,
            "scope": json.loads(row.scope_json),
            "reason": row.reason,
            "is_active": row.is_active,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    async def list_rules(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            stmt = select(PolicyRuleRow).order_by(PolicyRuleRow.created_at.desc())
            if active_only:
                stmt = stmt.where(PolicyRuleRow.is_active.is_(True))
            rows = (await session.execute(stmt)).scalars().all()
            return [self._rule_dict(row) for row in rows]

    async def update_rule(
        self,
        rule_id: str,
        *,
        effect: str | None = None,
        scope: dict[str, Any] | None = None,
        reason: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(PolicyRuleRow, rule_id)
            if row is None:
                raise NotFoundError("policy_rule", rule_id)
            new_effect = effect if effect is not None else row.effect
            new_scope = json.loads(row.scope_json) if scope is None else scope
            validated_scope = self._validate_rule(effect=new_effect, scope=new_scope)
            row.effect = new_effect
            row.scope_json = json.dumps(validated_scope, sort_keys=True)
            if reason is not None:
                row.reason = reason
            if is_active is not None:
                row.is_active = is_active
            row.updated_at = utc_now()
            await self._audit(session, "user", "safety.rule.update", "updated", {"rule_id": rule_id})
            await session.commit()
            return self._rule_dict(row)

    async def delete_rule(self, rule_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(PolicyRuleRow, rule_id)
            if row is None:
                raise NotFoundError("policy_rule", rule_id)
            row.is_active = False
            row.updated_at = utc_now()
            await self._audit(session, "user", "safety.rule.delete", "deactivated", {"rule_id": rule_id})
            await session.commit()
            return {"id": rule_id, "deleted": True}

    def check_rule(
        self,
        *,
        actor: str,
        action: str,
        effect: str,
        scope: dict[str, Any] | None = None,
        reason: str = "",
        sample_actor: str | None = None,
        sample_action: str | None = None,
        sample_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Validate a draft rule and simulate how it evaluates a sample action without persisting."""
        validated_scope = self._validate_rule(effect=effect, scope=scope)
        s_actor = sample_actor or actor
        s_action = sample_action or action
        s_payload = sample_payload or {}
        matches = (actor in (s_actor, "*")) and (action in (s_action, "*"))
        outcome = "not_matched"
        reasons: list[str] = []
        if matches:
            outcome = effect
            folder = s_payload.get("folder") or s_payload.get("path")
            if validated_scope.get("folder_prefix"):
                root = Path(validated_scope["folder_prefix"]).expanduser().resolve()
                if not folder or not Path(folder).expanduser().resolve().is_relative_to(root):
                    outcome = "deny"
                    reasons.append("Sample path is outside folder_prefix.")
            if validated_scope.get("max_spend_usd") is not None:
                spend = s_payload.get("spend_usd")
                if not isinstance(spend, (int, float)) or isinstance(spend, bool) or not math.isfinite(spend) or spend < 0 or spend > validated_scope["max_spend_usd"]:
                    outcome = "deny"
                    reasons.append("Sample spend exceeds max_spend_usd or is invalid.")
        return {
            "valid": True,
            "normalized_scope": validated_scope,
            "matches_sample": matches,
            "sample_outcome": outcome,
            "reasons": reasons or ([reason] if reason else []),
        }

    async def list_approvals(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            await session.execute(text("BEGIN IMMEDIATE"))
            rows = (await session.execute(
                select(ApprovalRequestRow).order_by(ApprovalRequestRow.created_at.desc()).limit(limit)
            )).scalars().all()
            now = utc_now()
            changed = False
            for row in rows:
                if row.status == "pending" and self._aware(row.expires_at) <= now:
                    row.status = "denied"
                    row.decided_at = now
                    row.decision_reason = "expired"
                    await self._audit(session, row.actor, row.action, "expired_denial", json.loads(row.payload_json))
                    changed = True
            if changed:
                await session.commit()
            result = [
                {
                    "id": row.id,
                    "actor": row.actor,
                    "action": row.action,
                    "payload": json.loads(row.payload_json),
                    "status": row.status,
                    "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                    "decided_at": row.decided_at.isoformat() if row.decided_at else None,
                    "decision_reason": row.decision_reason,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
                if status is None or row.status == status
            ]
            return result

    async def record_alert(self, *, actor: str, action: str, alert_type: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self._sessions() as session:
            await session.execute(text("BEGIN IMMEDIATE"))
            audit = await self._audit(session, actor, action, alert_type, details or {})
            await session.commit()
            return audit

    async def scan_and_redact(self, *, text_value: str, source: str = "manual") -> dict[str, Any]:
        """Detect common PII/secrets, mask them, and persist hidden-item metadata."""
        redacted = text_value
        events: list[dict[str, Any]] = []
        async with self._sessions() as session:
            for category, pattern in _PII_PATTERNS:
                for match in pattern.finditer(text_value):
                    raw = match.group(0)
                    masked = _mask_value(category, raw)
                    row = RedactionEventRow(
                        id=str(uuid.uuid4()),
                        category=category,
                        source=source,
                        masked_preview=masked,
                        raw_value=raw,
                        status="hidden",
                    )
                    session.add(row)
                    events.append({
                        "id": row.id,
                        "category": category,
                        "source": source,
                        "masked_preview": masked,
                        "status": "hidden",
                    })
                    redacted = redacted.replace(raw, masked)
            if events:
                await self._audit(session, current_actor.get(), "private_data:redact", "redacted", {"counts": {"items": len(events)}})
            await session.commit()
        return {"redacted_text": redacted, "items": events, "count": len(events)}

    async def list_redactions(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            stmt = select(RedactionEventRow).order_by(RedactionEventRow.created_at.desc()).limit(limit)
            if status:
                stmt = stmt.where(RedactionEventRow.status == status)
            rows = (await session.execute(stmt)).scalars().all()
            return [
                {
                    "id": row.id,
                    "category": row.category,
                    "source": row.source,
                    "masked_preview": row.masked_preview,
                    "status": row.status,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "revealed_at": row.revealed_at.isoformat() if row.revealed_at else None,
                }
                for row in rows
            ]

    async def reveal_redaction(self, redaction_id: str) -> dict[str, Any]:
        gate = await self.check(action="private_data:reveal", payload={"redaction_id": redaction_id})
        if not gate["executed"]:
            raise AssistantError("Revealing hidden data requires approval or is blocked in dry-run.", code=gate["decision"], status_code=409, details=gate)
        async with self._sessions() as session:
            row = await session.get(RedactionEventRow, redaction_id)
            if row is None:
                raise NotFoundError("redaction", redaction_id)
            row.status = "revealed"
            row.revealed_at = utc_now()
            await self._audit(session, current_actor.get(), "private_data:reveal", "revealed", {"category": row.category})
            await session.commit()
            return {
                "id": row.id,
                "category": row.category,
                "source": row.source,
                "raw_value": row.raw_value,
                "masked_preview": row.masked_preview,
                "status": row.status,
            }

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
        return [
            row for row in audit["records"]
            if row["decision"] in {"denied", "approval_required", "expired_denial", "unusual_spend", "unusual_file_access"}
        ]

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
