from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from tests.integration.test_m6_m7_prototype import _build_env


def test_m8_policy_approval_dry_run_and_audit(tmp_path: Path, monkeypatch) -> None:
    env = _build_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    headers = env["headers"]
    try:
        denied = client.post("/api/v1/safety/rules", headers=headers,
            json={"actor": "user", "action": "job:danger", "effect": "deny", "reason": "Blocked test"})
        assert denied.status_code == 201
        assert client.post("/api/v1/safety/decide", headers=headers,
            json={"actor": "user", "action": "job:danger"}).status_code == 403

        asked = client.post("/api/v1/safety/rules", headers=headers,
            json={"actor": "user", "action": "job:email", "effect": "ask"})
        assert asked.status_code == 201
        pending = client.post("/api/v1/safety/decide", headers=headers,
            json={"actor": "user", "action": "job:email", "payload": {"to": "test@example.com"}})
        assert pending.status_code == 200
        approval_id = pending.json()["approval_id"]
        approved = client.post(f"/api/v1/safety/approvals/{approval_id}", headers=headers,
            json={"approved": True, "reason": "Reviewed"})
        assert approved.json()["status"] == "approved"

        dry = client.post("/api/v1/safety/decide", headers=headers,
            json={"actor": "user", "action": "job:normal", "dry_run": True})
        assert dry.json()["decision"] == "dry_run"
        audit = client.get("/api/v1/safety/audit", headers=headers)
        assert audit.status_code == 200 and audit.json()["valid"] is True
        assert len(audit.json()["records"]) >= 4
        created = client.post("/api/v1/tasks", headers=headers, json={"title": "Disposable"})
        assert created.status_code == 201
        exported = client.post("/api/v1/safety/export", headers=headers, json={"scope": ["tasks"]})
        assert exported.status_code == 200 and any(item["title"] == "Disposable" for item in exported.json()["tasks"])
        preview = client.post("/api/v1/safety/erase", headers=headers, json={"scope": ["tasks"]})
        assert preview.json()["preview"] is True and preview.json()["counts"]["tasks"] >= 1
        erased = client.post("/api/v1/safety/erase", headers=headers, json={"scope": ["tasks"], "confirmation_token": preview.json()["confirmation_token"]})
        assert erased.json()["preview"] is False and erased.json()["erased"]["tasks"] >= 1

        folder_rule = client.post("/api/v1/safety/rules", headers=headers, json={
            "actor": "user", "action": "file:write", "effect": "allow",
            "scope": {"folder_prefix": "workspace/approved"}})
        assert folder_rule.status_code == 201
        assert client.post("/api/v1/safety/decide", headers=headers, json={
            "actor": "user", "action": "file:write", "payload": {"path": "workspace/approved/a.txt"}}).status_code == 200
        assert client.post("/api/v1/safety/decide", headers=headers, json={
            "actor": "user", "action": "file:write", "payload": {"path": "workspace/private/a.txt"}}).status_code == 403
        spend_rule = client.post("/api/v1/safety/rules", headers=headers, json={
            "actor": "user", "action": "purchase", "effect": "allow",
            "scope": {"max_spend_usd": 25}})
        assert spend_rule.status_code == 201
        assert client.post("/api/v1/safety/decide", headers=headers, json={
            "actor": "user", "action": "purchase", "payload": {"spend_usd": 30}}).status_code == 403
        alerts = client.get("/api/v1/safety/alerts", headers=headers)
        assert alerts.status_code == 200 and len(alerts.json()) >= 3

        mode = client.put("/api/v1/safety/mode", headers=headers, json={"dry_run": True})
        assert mode.status_code == 200 and mode.json()["dry_run"] is True
        before = client.get("/api/v1/tasks", headers=headers).json()
        simulated = client.post("/api/v1/tasks", headers=headers, json={"title": "Must not persist"})
        assert simulated.status_code == 409 and simulated.json()["code"] == "dry_run"
        assert client.get("/api/v1/tasks", headers=headers).json() == before
        client.put("/api/v1/safety/mode", headers=headers, json={"dry_run": False})
    finally:
        asyncio.run(env["engine"].dispose())
