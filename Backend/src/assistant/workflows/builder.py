"""M9 workflow builder: validation, versions, diff/restore, dry-run simulation, triggers & compensation."""
from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select

from assistant.db.models import (
    WorkflowBuilderRunRow,
    WorkflowRow,
    WorkflowTriggerRow,
    WorkflowVersionRow,
    utc_now,
)
from assistant.errors import AssistantError, NotFoundError
from assistant.services.safety import SafetyControlService

_STEP_TYPES = {"action", "condition", "loop", "subworkflow", "approval", "variable"}
_TRIGGER_TYPES = {"schedule", "file_change", "inbox_item", "calendar_event", "workflow_completed"}


def _eval_condition(expr: str, variables: dict[str, Any]) -> bool:
    raw = expr.strip()
    if "==" in raw:
        left, right = [p.strip() for p in raw.split("==", 1)]
        return str(variables.get(left, left)) == right.strip("'\"")
    if "!=" in raw:
        left, right = [p.strip() for p in raw.split("!=", 1)]
        return str(variables.get(left, left)) != right.strip("'\"")
    if " contains " in raw:
        left, right = [p.strip() for p in raw.split(" contains ", 1)]
        return right.strip("'\"") in str(variables.get(left, ""))
    return bool(variables.get(raw))


class WorkflowBuilderService:
    """Manages visual workflow definitions, versions, triggers, simulation, and compensating runs."""

    def __init__(
        self,
        sessions: Any,
        *,
        task_service: Any = None,
        note_service: Any = None,
    ) -> None:
        self._sessions = sessions
        self._task_svc = task_service
        self._note_svc = note_service

    @staticmethod
    def validate_definition(definition: dict[str, Any], *, known_workflow_ids: set[str] | None = None) -> dict[str, Any]:
        """Validate steps and edges, reporting errors pointing to the exact step_id."""
        errors: list[dict[str, str]] = []
        steps = definition.get("steps") or []
        edges = definition.get("edges") or []
        if not isinstance(steps, list) or not steps:
            return {"valid": False, "errors": [{"step_id": "", "field": "steps", "message": "Workflow must define at least one step."}]}

        step_ids: dict[str, dict[str, Any]] = {}
        for idx, step in enumerate(steps):
            sid = str(step.get("id", "")).strip()
            if not sid:
                errors.append({"step_id": f"#{idx}", "field": "id", "message": "Step is missing an id."})
                continue
            if sid in step_ids:
                errors.append({"step_id": sid, "field": "id", "message": f"Duplicate step id '{sid}'."})
                continue
            step_ids[sid] = step
            stype = step.get("type")
            if stype not in _STEP_TYPES:
                errors.append({"step_id": sid, "field": "type", "message": f"Unsupported step type '{stype}'."})
            cfg = step.get("config") or {}
            if stype == "condition" and not str(cfg.get("expression", "")).strip():
                errors.append({"step_id": sid, "field": "config.expression", "message": "Condition step requires an expression."})
            if stype == "approval" and not str(cfg.get("prompt", "")).strip():
                errors.append({"step_id": sid, "field": "config.prompt", "message": "Approval step requires a prompt."})
            if stype == "subworkflow":
                target = str(cfg.get("workflow_id", "")).strip()
                if not target:
                    errors.append({"step_id": sid, "field": "config.workflow_id", "message": "Sub-workflow step requires workflow_id."})
                elif known_workflow_ids is not None and target not in known_workflow_ids:
                    errors.append({"step_id": sid, "field": "config.workflow_id", "message": f"Sub-workflow '{target}' does not exist."})
            if stype == "loop":
                iters = cfg.get("max_iterations", 1)
                if not isinstance(iters, int) or iters < 1 or iters > 50:
                    errors.append({"step_id": sid, "field": "config.max_iterations", "message": "Loop max_iterations must be an integer between 1 and 50."})

        adj: dict[str, list[str]] = {sid: [] for sid in step_ids}
        for edge in edges:
            src = str(edge.get("from", "")).strip()
            dst = str(edge.get("to", "")).strip()
            if src not in step_ids:
                errors.append({"step_id": src or "(empty)", "field": "edges.from", "message": f"Edge references unknown source step '{src}'."})
            if dst not in step_ids:
                errors.append({"step_id": src or "(empty)", "field": "edges.to", "message": f"Edge references unknown target step '{dst}'."})
            if src in step_ids and dst in step_ids:
                adj[src].append(dst)

        # Detect cycles via DFS
        visiting: set[str] = set()
        visited: set[str] = set()

        def _dfs(node: str) -> None:
            visiting.add(node)
            for nxt in adj.get(node, []):
                if nxt in visiting:
                    errors.append({"step_id": nxt, "field": "edges", "message": f"Cycle detected involving step '{node}' -> '{nxt}'."})
                elif nxt not in visited:
                    _dfs(nxt)
            visiting.remove(node)
            visited.add(node)

        for sid in step_ids:
            if sid not in visited:
                _dfs(sid)

        return {"valid": not errors, "errors": errors, "step_count": len(step_ids), "edge_count": len(edges)}

    @staticmethod
    def _workflow_dict(row: WorkflowRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description,
            "version": row.version,
            "definition": json.loads(row.definition_json),
            "is_active": row.is_active,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @staticmethod
    def _run_dict(row: WorkflowBuilderRunRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "workflow_id": row.workflow_id,
            "workflow_version": row.workflow_version,
            "status": row.status,
            "dry_run": row.dry_run,
            "trigger_source": row.trigger_source,
            "input": json.loads(row.input_json),
            "variables": json.loads(row.variables_json),
            "steps": json.loads(row.steps_json),
            "compensated_steps": json.loads(row.compensated_json),
            "error_message": row.error_message,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        }

    async def list_workflows(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(
                select(WorkflowRow).where(WorkflowRow.deleted_at.is_(None)).order_by(WorkflowRow.updated_at.desc())
            )).scalars().all()
            return [self._workflow_dict(row) for row in rows]

    async def get_workflow(self, workflow_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(WorkflowRow, workflow_id)
            if row is None or row.deleted_at is not None:
                raise NotFoundError("workflow", workflow_id)
            return self._workflow_dict(row)

    async def create_workflow(
        self,
        *,
        name: str,
        description: str = "",
        definition: dict[str, Any],
        summary: str = "Initial version",
    ) -> dict[str, Any]:
        async with self._sessions() as session:
            existing_ids = {r.id for r in (await session.execute(select(WorkflowRow))).scalars().all()}
            check = self.validate_definition(definition, known_workflow_ids=existing_ids)
            if not check["valid"]:
                raise AssistantError("Workflow validation failed.", code="workflow_invalid", status_code=422, details=check)
            wid = str(uuid.uuid4())
            defn_json = json.dumps(definition, sort_keys=True)
            row = WorkflowRow(
                id=wid,
                version=1,
                name=name.strip(),
                description=description,
                definition_json=defn_json,
                is_active=True,
            )
            ver = WorkflowVersionRow(
                id=str(uuid.uuid4()),
                workflow_id=wid,
                version=1,
                definition_json=defn_json,
                summary=summary,
            )
            session.add(row)
            session.add(ver)
            await session.commit()
            return self._workflow_dict(row)

    async def update_workflow(
        self,
        workflow_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        definition: dict[str, Any] | None = None,
        summary: str = "Updated version",
    ) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(WorkflowRow, workflow_id)
            if row is None or row.deleted_at is not None:
                raise NotFoundError("workflow", workflow_id)
            if definition is not None:
                existing_ids = {r.id for r in (await session.execute(select(WorkflowRow))).scalars().all()}
                check = self.validate_definition(definition, known_workflow_ids=existing_ids)
                if not check["valid"]:
                    raise AssistantError("Workflow validation failed.", code="workflow_invalid", status_code=422, details=check)
                row.definition_json = json.dumps(definition, sort_keys=True)
                row.version += 1
                session.add(WorkflowVersionRow(
                    id=str(uuid.uuid4()),
                    workflow_id=row.id,
                    version=row.version,
                    definition_json=row.definition_json,
                    summary=summary,
                ))
            if name is not None:
                row.name = name.strip()
            if description is not None:
                row.description = description
            row.updated_at = utc_now()
            await session.commit()
            return self._workflow_dict(row)

    async def validate_workflow(self, workflow_id: str, definition: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self._sessions() as session:
            existing_ids = {r.id for r in (await session.execute(select(WorkflowRow))).scalars().all()}
            if definition is None:
                row = await session.get(WorkflowRow, workflow_id)
                if row is None or row.deleted_at is not None:
                    raise NotFoundError("workflow", workflow_id)
                definition = json.loads(row.definition_json)
            return self.validate_definition(definition, known_workflow_ids=existing_ids)

    async def list_versions(self, workflow_id: str) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(
                select(WorkflowVersionRow)
                .where(WorkflowVersionRow.workflow_id == workflow_id)
                .order_by(WorkflowVersionRow.version.desc())
            )).scalars().all()
            return [
                {
                    "id": row.id,
                    "workflow_id": row.workflow_id,
                    "version": row.version,
                    "summary": row.summary,
                    "definition": json.loads(row.definition_json),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]

    async def compare_versions(self, workflow_id: str, left: int, right: int) -> dict[str, Any]:
        versions = {v["version"]: v for v in await self.list_versions(workflow_id)}
        if left not in versions:
            raise NotFoundError("workflow_version", f"{workflow_id}@v{left}")
        if right not in versions:
            raise NotFoundError("workflow_version", f"{workflow_id}@v{right}")
        l_steps = {s["id"]: s for s in versions[left]["definition"].get("steps", [])}
        r_steps = {s["id"]: s for s in versions[right]["definition"].get("steps", [])}
        return {
            "workflow_id": workflow_id,
            "left": left,
            "right": right,
            "added_steps": sorted(set(r_steps) - set(l_steps)),
            "removed_steps": sorted(set(l_steps) - set(r_steps)),
            "changed_steps": sorted(sid for sid in set(l_steps) & set(r_steps) if l_steps[sid] != r_steps[sid]),
            "edges_changed": versions[left]["definition"].get("edges", []) != versions[right]["definition"].get("edges", []),
        }

    async def restore_version(self, workflow_id: str, version: int) -> dict[str, Any]:
        versions = {v["version"]: v for v in await self.list_versions(workflow_id)}
        if version not in versions:
            raise NotFoundError("workflow_version", f"{workflow_id}@v{version}")
        return await self.update_workflow(
            workflow_id,
            definition=versions[version]["definition"],
            summary=f"Restored from version {version}",
        )

    async def add_trigger(self, workflow_id: str, *, trigger_type: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
        if trigger_type not in _TRIGGER_TYPES:
            raise ValueError(f"Unsupported trigger_type '{trigger_type}'.")
        await self.get_workflow(workflow_id)
        async with self._sessions() as session:
            row = WorkflowTriggerRow(
                id=str(uuid.uuid4()),
                workflow_id=workflow_id,
                trigger_type=trigger_type,
                config_json=json.dumps(config or {}),
                is_active=True,
            )
            session.add(row)
            await session.commit()
            return {
                "id": row.id,
                "workflow_id": row.workflow_id,
                "trigger_type": row.trigger_type,
                "config": config or {},
                "is_active": row.is_active,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }

    async def list_triggers(self, workflow_id: str) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(
                select(WorkflowTriggerRow).where(WorkflowTriggerRow.workflow_id == workflow_id)
            )).scalars().all()
            return [
                {
                    "id": row.id,
                    "workflow_id": row.workflow_id,
                    "trigger_type": row.trigger_type,
                    "config": json.loads(row.config_json),
                    "is_active": row.is_active,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]

    async def delete_trigger(self, trigger_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(WorkflowTriggerRow, trigger_id)
            if row is None:
                raise NotFoundError("workflow_trigger", trigger_id)
            await session.delete(row)
            await session.commit()
            return {"id": trigger_id, "deleted": True}

    async def fire_trigger(self, trigger_type: str, payload: dict[str, Any] | None = None, *, dry_run: bool = False) -> list[dict[str, Any]]:
        if trigger_type not in _TRIGGER_TYPES:
            raise ValueError(f"Unsupported trigger_type '{trigger_type}'.")
        async with self._sessions() as session:
            rows = (await session.execute(
                select(WorkflowTriggerRow).where(
                    WorkflowTriggerRow.trigger_type == trigger_type,
                    WorkflowTriggerRow.is_active.is_(True),
                )
            )).scalars().all()
        runs: list[dict[str, Any]] = []
        for row in rows:
            cfg = json.loads(row.config_json)
            if trigger_type == "workflow_completed" and cfg.get("source_workflow_id"):
                if (payload or {}).get("workflow_id") != cfg["source_workflow_id"]:
                    continue
            runs.append(await self.execute(
                row.workflow_id,
                input_data=payload or {},
                dry_run=dry_run,
                trigger_source=f"trigger:{trigger_type}:{row.id}",
            ))
        return runs

    async def execute(
        self,
        workflow_id: str,
        *,
        input_data: dict[str, Any] | None = None,
        dry_run: bool = False,
        trigger_source: str = "manual",
        _depth: int = 0,
    ) -> dict[str, Any]:
        if _depth > 5:
            raise AssistantError("Sub-workflow recursion depth exceeded.", code="workflow_recursion", status_code=422)
        wf = await self.get_workflow(workflow_id)
        definition = wf["definition"]
        steps: dict[str, dict[str, Any]] = {s["id"]: s for s in definition.get("steps", [])}
        edges: list[dict[str, Any]] = definition.get("edges", [])
        incoming = {e["to"] for e in edges}
        start_nodes = [s["id"] for s in definition.get("steps", []) if s["id"] not in incoming]
        if not start_nodes:
            start_nodes = [definition["steps"][0]["id"]]

        variables: dict[str, Any] = dict(definition.get("variables") or {})
        variables.update(input_data or {})
        step_results: list[dict[str, Any]] = []
        undo_stack: list[tuple[str, str, str]] = []
        compensated: list[dict[str, Any]] = []
        status_out = "completed"
        error_message: str | None = None

        run_id = str(uuid.uuid4())
        current_id: str | None = start_nodes[0]
        visited_guard = 0

        try:
            while current_id is not None and visited_guard < 100:
                visited_guard += 1
                step = steps[current_id]
                stype = step["type"]
                cfg = step.get("config") or {}
                next_branch: str | None = None

                if dry_run:
                    step_results.append({
                        "step_id": current_id,
                        "type": stype,
                        "status": "would_do",
                        "detail": f"Would execute {stype} step '{step.get('label', current_id)}'",
                    })
                elif stype == "variable":
                    key = cfg.get("key")
                    if key:
                        variables[key] = cfg.get("value")
                    step_results.append({"step_id": current_id, "type": stype, "status": "completed", "key": key, "value": cfg.get("value")})
                elif stype == "condition":
                    matched = _eval_condition(str(cfg.get("expression", "")), variables)
                    next_branch = "true" if matched else "false"
                    step_results.append({"step_id": current_id, "type": stype, "status": "completed", "result": matched})
                elif stype == "loop":
                    max_iters = int(cfg.get("max_iterations", 1))
                    key = cfg.get("counter_var", f"{current_id}_iter")
                    for idx in range(max_iters):
                        variables[key] = idx + 1
                    step_results.append({"step_id": current_id, "type": stype, "status": "completed", "iterations": max_iters})
                elif stype == "approval":
                    safety = SafetyControlService(self._sessions)
                    gate = await safety.decide(
                        actor="workflow",
                        action=f"workflow.approval:{workflow_id}:{current_id}",
                        payload={"prompt": cfg.get("prompt", ""), "workflow_id": workflow_id},
                    )
                    if gate["decision"] != "allow":
                        status_out = "awaiting_approval"
                        step_results.append({"step_id": current_id, "type": stype, "status": "awaiting_approval", "gate": gate})
                        break
                    step_results.append({"step_id": current_id, "type": stype, "status": "approved"})
                elif stype == "subworkflow":
                    sub_res = await self.execute(
                        str(cfg["workflow_id"]),
                        input_data=variables,
                        dry_run=dry_run,
                        trigger_source=f"subworkflow:{workflow_id}:{current_id}",
                        _depth=_depth + 1,
                    )
                    step_results.append({"step_id": current_id, "type": stype, "status": sub_res["status"], "sub_run_id": sub_res["id"]})
                    if sub_res["status"] == "failed":
                        raise RuntimeError(f"Sub-workflow '{cfg['workflow_id']}' failed: {sub_res.get('error_message')}")
                elif stype == "action":
                    kind = cfg.get("action_kind", "noop")
                    if kind == "fail_test":
                        raise RuntimeError(str(cfg.get("message", "Simulated step failure.")))
                    if kind == "create_task" and self._task_svc is not None:
                        created = await self._task_svc.create(
                            title=str(cfg.get("title", f"Workflow task ({current_id})")),
                            description=str(cfg.get("description", "")),
                            changed_by=f"workflow:{workflow_id}",
                        )
                        undo_stack.append((current_id, "task", created["id"]))
                        variables["last_task_id"] = created["id"]
                        step_results.append({"step_id": current_id, "type": stype, "status": "completed", "created_task_id": created["id"]})
                    elif kind == "create_note" and self._note_svc is not None:
                        created = await self._note_svc.create(
                            title=str(cfg.get("title", f"Workflow note ({current_id})")),
                            content=str(cfg.get("content", "")),
                            changed_by=f"workflow:{workflow_id}",
                        )
                        undo_stack.append((current_id, "note", created["id"]))
                        variables["last_note_id"] = created["id"]
                        step_results.append({"step_id": current_id, "type": stype, "status": "completed", "created_note_id": created["id"]})
                    elif kind == "set_var":
                        k = cfg.get("key")
                        if k:
                            variables[k] = cfg.get("value")
                        step_results.append({"step_id": current_id, "type": stype, "status": "completed", "key": k})
                    else:
                        step_results.append({"step_id": current_id, "type": stype, "status": "completed", "action_kind": kind})

                outgoing = [e for e in edges if e["from"] == current_id]
                if not outgoing:
                    current_id = None
                elif next_branch is not None:
                    matched_edge = next((e for e in outgoing if str(e.get("condition", "")).lower() == next_branch), None)
                    current_id = matched_edge["to"] if matched_edge else None
                else:
                    current_id = outgoing[0]["to"]
        except Exception as exc:
            status_out = "failed"
            error_message = str(exc)
            step_results.append({"step_id": current_id, "status": "failed", "error": error_message})
            # Compensate earlier completed steps in reverse order
            for comp_step_id, entity_kind, entity_id in reversed(undo_stack):
                try:
                    if entity_kind == "task" and self._task_svc is not None:
                        await self._task_svc.delete(entity_id, changed_by=f"workflow_undo:{workflow_id}")
                    elif entity_kind == "note" and self._note_svc is not None:
                        await self._note_svc.delete(entity_id, changed_by=f"workflow_undo:{workflow_id}")
                    compensated.append({"step_id": comp_step_id, "entity": entity_kind, "entity_id": entity_id, "status": "undone"})
                except Exception as comp_exc:
                    compensated.append({"step_id": comp_step_id, "entity": entity_kind, "entity_id": entity_id, "status": "undo_failed", "error": str(comp_exc)})

        now = utc_now()
        async with self._sessions() as session:
            row = WorkflowBuilderRunRow(
                id=run_id,
                workflow_id=workflow_id,
                workflow_version=wf["version"],
                status=status_out,
                dry_run=dry_run,
                trigger_source=trigger_source,
                input_json=json.dumps(input_data or {}, default=str),
                variables_json=json.dumps(variables, default=str),
                steps_json=json.dumps(step_results, default=str),
                compensated_json=json.dumps(compensated, default=str),
                error_message=error_message,
                started_at=now,
                finished_at=now,
            )
            session.add(row)
            await session.commit()
            result = self._run_dict(row)

        if not dry_run and status_out == "completed" and _depth == 0:
            await self.fire_trigger("workflow_completed", {"workflow_id": workflow_id, "run_id": run_id})
        return result

    async def list_runs(self, workflow_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(
                select(WorkflowBuilderRunRow)
                .where(WorkflowBuilderRunRow.workflow_id == workflow_id)
                .order_by(WorkflowBuilderRunRow.started_at.desc())
                .limit(limit)
            )).scalars().all()
            return [self._run_dict(row) for row in rows]

    async def get_run(self, run_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(WorkflowBuilderRunRow, run_id)
            if row is None:
                raise NotFoundError("workflow_builder_run", run_id)
            return self._run_dict(row)
