from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from tests.integration.test_m6_m7_prototype import _build_env


def test_m9_routing_custom_assistants_and_plugins(tmp_path: Path, monkeypatch) -> None:
    env = _build_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    headers = env["headers"]
    try:
        # 1. Built-in single-intent routing
        cal = client.post("/api/v1/router/dispatch", headers=headers, json={"message": "Schedule a meeting tomorrow"})
        assert cal.status_code == 200
        assert cal.json()["none_fits"] is False
        assert "calendar" in cal.json()["handled_by"]

        # 2. Multi-intent routing
        multi = client.post("/api/v1/router/dispatch", headers=headers, json={"message": "Schedule a meeting and create a task deadline"})
        assert multi.status_code == 200
        assert set(["calendar", "task"]).issubset(set(multi.json()["handled_by"]))

        # 3. None-fits case
        none = client.post("/api/v1/router/dispatch", headers=headers, json={"message": "xyzzy plugh"})
        assert none.status_code == 200 and none.json()["none_fits"] is True

        # 4. Feedback ("wrong assistant")
        fb = client.post("/api/v1/router/feedback", headers=headers, json={
            "message": "Schedule a meeting",
            "predicted_assistants": ["calendar"],
            "corrected_assistant": "task",
            "note": "Meant a reminder task",
        })
        assert fb.status_code == 201
        assert len(client.get("/api/v1/router/feedback", headers=headers).json()) == 1

        # 5. Custom assistant creation + routing
        ca = client.post("/api/v1/assistants/custom", headers=headers, json={
            "name": "budget_helper",
            "description": "Tracks budgets",
            "system_prompt": "Help with budgets.",
            "routing_keywords": ["invoice", "budget"],
            "permissions": ["notes:read", "tasks:write"],
        })
        assert ca.status_code == 201
        ca_id = ca.json()["id"]
        routed = client.post("/api/v1/router/dispatch", headers=headers, json={"message": "Check my invoice budget"})
        assert "budget_helper" in routed.json()["handled_by"]
        assert client.patch(f"/api/v1/assistants/custom/{ca_id}", headers=headers, json={"is_active": False}).status_code == 200
        assert client.delete(f"/api/v1/assistants/custom/{ca_id}", headers=headers).status_code == 200

        # 6. Plugins CRUD with permissions
        pl = client.post("/api/v1/plugins", headers=headers, json={
            "name": "local_csv_reader",
            "kind": "local_tool",
            "permissions": ["files:read"],
        })
        assert pl.status_code == 201
        pl_id = pl.json()["id"]
        assert client.get("/api/v1/plugins", headers=headers).json()[0]["permissions"] == ["files:read"]
        assert client.patch(f"/api/v1/plugins/{pl_id}", headers=headers, json={"is_enabled": False}).status_code == 200
        assert client.delete(f"/api/v1/plugins/{pl_id}", headers=headers).status_code == 200
    finally:
        asyncio.run(env["engine"].dispose())


def test_m9_workflow_builder_versions_simulate_triggers_and_compensation(tmp_path: Path, monkeypatch) -> None:
    env = _build_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    headers = env["headers"]
    try:
        # 1. Invalid workflow returns errors pointing to exact step_id
        bad_wf = client.post("/api/v1/workflows", headers=headers, json={
            "name": "Broken",
            "definition": {
                "steps": [
                    {"id": "s1", "type": "condition", "config": {}},
                    {"id": "s2", "type": "unknown_type", "config": {}},
                ],
                "edges": [{"from": "s1", "to": "s2"}, {"from": "s2", "to": "s1"}],
            },
        })
        assert bad_wf.status_code == 422
        err_steps = {e["step_id"] for e in bad_wf.json()["details"]["errors"]}
        assert "s1" in err_steps and "s2" in err_steps

        # 2. Valid workflow with variable, condition, loop, task action
        v1_def = {
            "variables": {"flag": "yes"},
            "steps": [
                {"id": "set_v", "type": "variable", "config": {"key": "day", "value": "Friday"}},
                {"id": "cond", "type": "condition", "config": {"expression": "flag == yes"}},
                {"id": "lp", "type": "loop", "config": {"max_iterations": 3, "counter_var": "count"}},
                {"id": "mk_task", "type": "action", "config": {"action_kind": "create_task", "title": "Weekly Summary"}},
            ],
            "edges": [
                {"from": "set_v", "to": "cond"},
                {"from": "cond", "to": "lp", "condition": "true"},
                {"from": "lp", "to": "mk_task"},
            ],
        }
        wf = client.post("/api/v1/workflows", headers=headers, json={"name": "Weekly Routine", "definition": v1_def})
        assert wf.status_code == 201
        wf_id = wf.json()["id"]

        # 3. Simulate (dry-run) must NOT create a task
        sim = client.post(f"/api/v1/workflows/{wf_id}/simulate", headers=headers, json={"input": {}})
        assert sim.status_code == 200 and sim.json()["dry_run"] is True
        assert all(s["status"] == "would_do" for s in sim.json()["steps"])
        assert client.get("/api/v1/tasks", headers=headers).json() == []

        # 4. Real run executes variable, condition, loop and creates task
        run = client.post(f"/api/v1/workflows/{wf_id}/run", headers=headers, json={"input": {}})
        assert run.status_code == 200 and run.json()["status"] == "completed"
        assert run.json()["variables"]["count"] == 3
        assert len(client.get("/api/v1/tasks", headers=headers).json()) == 1

        # 5. Version update, compare, restore
        v2_def = {
            **v1_def,
            "steps": v1_def["steps"] + [{"id": "fail_step", "type": "action", "config": {"action_kind": "fail_test", "message": "boom"}}],
            "edges": v1_def["edges"] + [{"from": "mk_task", "to": "fail_step"}],
        }
        updated = client.put(f"/api/v1/workflows/{wf_id}", headers=headers, json={"definition": v2_def, "summary": "Add failing step"})
        assert updated.status_code == 200 and updated.json()["version"] == 2
        cmp = client.get(f"/api/v1/workflows/{wf_id}/versions/compare?left=1&right=2", headers=headers)
        assert cmp.status_code == 200 and cmp.json()["added_steps"] == ["fail_step"]

        # 6. Running v2 creates a task then fails -> automatically compensates (soft-deletes) the task!
        before_count = len(client.get("/api/v1/tasks", headers=headers).json())
        failed_run = client.post(f"/api/v1/workflows/{wf_id}/run", headers=headers, json={"input": {}})
        assert failed_run.status_code == 200 and failed_run.json()["status"] == "failed"
        assert len(failed_run.json()["compensated_steps"]) == 1
        assert failed_run.json()["compensated_steps"][0]["status"] == "undone"
        assert len(client.get("/api/v1/tasks", headers=headers).json()) == before_count

        # 7. Restore v1 -> becomes v3
        restored = client.post(f"/api/v1/workflows/{wf_id}/versions/1/restore", headers=headers)
        assert restored.status_code == 200 and restored.json()["version"] == 3

        # 8. Trigger firing
        trig = client.post(f"/api/v1/workflows/{wf_id}/triggers", headers=headers, json={"trigger_type": "file_change", "config": {"pattern": "*.md"}})
        assert trig.status_code == 201
        trig_id = trig.json()["id"]
        fired = client.post("/api/v1/workflows/triggers/fire", headers=headers, json={"trigger_type": "file_change", "payload": {"file": "a.md"}, "dry_run": True})
        assert fired.status_code == 200 and len(fired.json()) == 1
        assert client.delete(f"/api/v1/workflows/triggers/{trig_id}", headers=headers).status_code == 200

        # 9. Run history
        runs = client.get(f"/api/v1/workflows/{wf_id}/runs", headers=headers)
        assert runs.status_code == 200 and len(runs.json()) >= 3

        # 10. Approval step pauses workflow when ask rule matches
        ap_wf = client.post("/api/v1/workflows", headers=headers, json={
            "name": "Needs Approval",
            "definition": {"steps": [{"id": "ap", "type": "approval", "config": {"prompt": "Send summary?"}}], "edges": []},
        })
        assert ap_wf.status_code == 201
        ap_wf_id = ap_wf.json()["id"]
        rule = client.post("/api/v1/safety/rules", headers=headers, json={
            "actor": "workflow",
            "action": f"workflow.approval:{ap_wf_id}:ap",
            "effect": "ask",
        })
        assert rule.status_code == 201
        paused = client.post(f"/api/v1/workflows/{ap_wf_id}/run", headers=headers, json={"input": {}})
        assert paused.status_code == 200 and paused.json()["status"] == "awaiting_approval"
    finally:
        asyncio.run(env["engine"].dispose())
