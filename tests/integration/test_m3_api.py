"""Offline FastAPI TestClient suite for Milestone 3."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from assistant.api import create_app
from assistant.config import Settings, SettingsManager
from assistant.db import (
    AssistantRepository,
    create_database_engine,
    create_session_factory,
    upgrade_db,
)
from assistant.observability import RunTracker
from assistant.services import EventHookBus


@pytest.fixture()
def api_env(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("do-not-read", encoding="utf-8")

    db_path = tmp_path / "data" / "assistant.db"
    upgrade_db(db_path)

    env = {
        "ASSISTANT_DATA_DIR": str(tmp_path / "data"),
        "ASSISTANT_API_TOKEN": "eval-token-123",
        "ASSISTANT_ALLOWED_WORKSPACES": str(workspace),
        "ASSISTANT_RATE_LIMIT_PER_MINUTE": "50",
        "ASSISTANT_MAX_REQUEST_BYTES": "4096",
    }
    settings = Settings.from_sources(environ=env)
    mgr = SettingsManager(settings, environ=env)
    tracker = RunTracker(settings)

    engine = create_database_engine(db_path)
    repo = AssistantRepository(create_session_factory(engine))
    hooks = EventHookBus(repo)
    hooks.register("eval_hook", lambda _ev, _p: None)

    app = create_app(mgr, repo, db_path=db_path, hooks=hooks, tracker=tracker)
    client = TestClient(app)
    headers = {"Authorization": "Bearer eval-token-123"}

    yield {
        "client": client,
        "headers": headers,
        "outside": outside,
        "tracker": tracker,
        "mgr": mgr,
        "env": env,
    }
    asyncio.run(engine.dispose())


def test_auth_and_system_info(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/tasks").status_code == 403
    info = client.get("/api/v1/system/info", headers=api_env["headers"])
    assert info.status_code == 200
    assert info.json()["alembic_revision"] == "0008"


def test_workspace_boundary_blocks_escape(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = api_env["headers"]

    w = client.post(
        "/api/v1/files",
        headers=headers,
        json={"path": "notes/demo.txt", "content": "Hello evaluator"},
    )
    assert w.status_code == 200
    assert (
        client.get("/api/v1/files/content", headers=headers, params={"path": "notes/demo.txt"})
        .json()["content"]
        == "Hello evaluator"
    )
    assert (
        client.get("/api/v1/files/content", headers=headers, params={"path": "../outside/secret.txt"})
        .status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/files/content",
            headers=headers,
            params={"path": str(api_env["outside"] / "secret.txt")},
        ).status_code
        == 403
    )


def test_idempotency_conflict_and_history_endpoints(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = {**api_env["headers"], "Idempotency-Key": "idem-1"}

    t1 = client.post("/api/v1/tasks", headers=headers, json={"title": "Import", "priority": 1})
    assert t1.status_code == 201
    t2 = client.post("/api/v1/tasks", headers=headers, json={"title": "Import", "priority": 1})
    assert t2.json()["id"] == t1.json()["id"]
    assert len(client.get("/api/v1/tasks", headers=api_env["headers"]).json()) == 1

    # Different payload with same Idempotency-Key -> 409
    t3 = client.post("/api/v1/tasks", headers=headers, json={"title": "Changed", "priority": 2})
    assert t3.status_code == 409

    # Note history + restore endpoints
    n = client.post(
        "/api/v1/notes",
        headers=api_env["headers"],
        json={"title": "Eval", "content": "v1"},
    ).json()
    client.patch(
        f"/api/v1/notes/{n['id']}",
        headers=api_env["headers"],
        json={"expected_version": 1, "content": "v2"},
    )
    stale = client.patch(
        f"/api/v1/notes/{n['id']}",
        headers=api_env["headers"],
        json={"expected_version": 1, "content": "v3", "on_conflict": "raise"},
    )
    assert stale.status_code == 409

    hist = client.get(f"/api/v1/notes/{n['id']}/history", headers=api_env["headers"]).json()
    assert [h["operation"] for h in hist] == ["create", "update"]
    restored = client.post(
        f"/api/v1/notes/{n['id']}/restore/1", headers=api_env["headers"]
    ).json()
    assert restored["content"] == "v1"


def test_record_paging_search_and_deleted_note_restore(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = api_env["headers"]
    for title in ("Alpha paging", "Beta paging", "Gamma paging"):
        assert client.post("/api/v1/tasks", headers=headers, json={"title": title}).status_code == 201
    page = client.get("/api/v1/tasks", headers=headers, params={"q": "paging", "sort_by": "title", "descending": "false", "offset": 1, "limit": 1}).json()
    assert page["total"] == 3 and len(page["items"]) == 1 and page["offset"] == 1
    note = client.post("/api/v1/notes", headers=headers, json={"title": "Restore me", "content": "visible"}).json()
    assert client.delete(f"/api/v1/notes/{note['id']}", headers=headers).status_code == 200
    deleted = client.get("/api/v1/notes", headers=headers, params={"include_deleted": "true"}).json()
    assert any(item["id"] == note["id"] for item in deleted["items"])
    assert client.post(f"/api/v1/notes/{note['id']}/restore", headers=headers).status_code == 200


def test_recurring_events_dst_overrides_and_clashes(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = api_env["headers"]

    ev = client.post(
        "/api/v1/events",
        headers=headers,
        json={
            "title": "Standup",
            "timezone": "America/New_York",
            "start_at": "2026-03-01T09:00:00-05:00",
            "end_at": "2026-03-01T09:30:00-05:00",
            "recurrence": {"freq": "weekly", "interval": 1, "count": 4},
            "exdates": ["2026-03-15"],
            "overrides": {
                "2026-03-08": {
                    "title": "Moved Standup",
                    "start_at": "2026-03-08T11:00:00-04:00",
                    "end_at": "2026-03-08T11:30:00-04:00",
                }
            },
        },
    )
    assert ev.status_code == 201

    occs = client.get(
        "/api/v1/events",
        headers=headers,
        params={"start": "2026-03-01T00:00:00Z", "end": "2026-03-25T00:00:00Z"},
    ).json()
    assert [o["occurrence_key"] for o in occs] == ["2026-03-01", "2026-03-08", "2026-03-22"]
    assert occs[1]["title"] == "Moved Standup"
    assert occs[2]["start_at"].startswith("2026-03-22T09:00:00-04:00")

    one = client.patch(f"/api/v1/events/{ev.json()['event']['id']}", headers=headers,
        json={"expected_version": 1, "edit_scope": "occurrence", "occurrence_key": "2026-03-22", "title": "Moved one"})
    assert one.status_code == 200
    updated = client.get("/api/v1/events", headers=headers,
        params={"start": "2026-03-20T00:00:00Z", "end": "2026-03-24T00:00:00Z"}).json()
    assert updated[0]["title"] == "Moved one"

    split = client.patch(f"/api/v1/events/{ev.json()['event']['id']}", headers=headers,
        json={"expected_version": 2, "edit_scope": "following", "occurrence_key": "2026-03-22", "title": "New series"})
    assert split.status_code == 200
    all_after = client.get("/api/v1/events", headers=headers,
        params={"start": "2026-03-01T00:00:00Z", "end": "2026-04-01T00:00:00Z"}).json()
    assert any(item["title"] == "New series" for item in all_after)

    clash = client.post(
        "/api/v1/events",
        headers=headers,
        json={
            "title": "Dentist",
            "timezone": "America/New_York",
            "start_at": "2026-03-22T09:15:00-04:00",
            "end_at": "2026-03-22T09:45:00-04:00",
        },
    )
    assert clash.status_code == 201
    assert len(clash.json()["clash_hints"]) == 1


def test_size_limit_rate_limit_hooks_and_observability(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = api_env["headers"]
    tracker: RunTracker = api_env["tracker"]
    mgr: SettingsManager = api_env["mgr"]

    big = client.post(
        "/api/v1/notes",
        headers=headers,
        json={"title": "Big", "content": "x" * 5000},
    )
    assert big.status_code == 413

    resp = client.post(
        "/api/v1/tasks",
        headers={**headers, "X-Request-ID": "eval-req-001"},
        json={"title": "Hook Check"},
    )
    assert resp.status_code == 201
    assert any(r["run_id"] == "eval-req-001" for r in tracker.list_runs())
    assert any(
        d["event_type"] == "task.created"
        for d in client.get("/api/v1/hooks", headers=headers).json()
    )

    api_env["env"]["ASSISTANT_RATE_LIMIT_PER_MINUTE"] = "2"
    mgr.reload()
    assert client.get("/api/v1/tasks", headers=headers).status_code == 429
