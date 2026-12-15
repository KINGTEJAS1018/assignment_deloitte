"""Automated offline tests for Milestone 3: Service Layer & Local API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from assistant.api import create_app
from assistant.core.config import SettingsManager, load_settings
from assistant.core.logging import SecretScrubber
from assistant.core.observability import ObservabilitySystem
from assistant.data import AssistantStore, DatabaseManager
from assistant.services import EventHookBus


@pytest.fixture()
def api_env(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("top-secret", encoding="utf-8")

    data_dir = tmp_path / "data"
    settings = load_settings(
        env_file=None,
        environ={
            "ASSISTANT_DATA_DIR": str(data_dir),
            "ASSISTANT_API_TOKEN": "test-local-token-123",
            "ASSISTANT_RATE_LIMIT_PER_MINUTE": "50",
        },
        run_overrides={"allowed_workspaces": [workspace], "max_request_bytes": 4096},
    )
    mgr = SettingsManager(settings)
    scrubber = SecretScrubber(["test-local-token-123"])
    obs = ObservabilitySystem(settings.observability_dir, scrubber=scrubber)
    db = DatabaseManager(settings.resolved_data_dir / settings.db_filename)
    store = AssistantStore(db, observability=obs)
    hooks = EventHookBus(store)
    received_hooks: list[tuple[str, dict]] = []
    hooks.register("local_script", lambda ev, payload: received_hooks.append((ev, payload)))

    app = create_app(mgr, store, hooks=hooks, observability=obs, scrubber=scrubber)
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-local-token-123"}

    yield {
        "client": client,
        "headers": headers,
        "workspace": workspace,
        "data_dir": data_dir,
        "outside": outside,
        "obs": obs,
        "mgr": mgr,
        "received_hooks": received_hooks,
    }
    db.dispose()


def test_auth_and_health_endpoint(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/tasks").status_code == 403
    assert (
        client.get("/api/v1/tasks", headers={"Authorization": "Bearer wrong"}).status_code == 403
    )
    res = client.get("/api/v1/tasks", headers=api_env["headers"])
    assert res.status_code == 200
    assert res.headers["X-API-Version"] == "v1"


def test_workspace_file_boundary_blocks_traversal(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = api_env["headers"]
    outside: Path = api_env["outside"]

    # Write & read inside workspace succeeds
    w = client.post(
        "/api/v1/files",
        headers=headers,
        json={"path": "notes/hello.txt", "content": "Namaste Lumora"},
    )
    assert w.status_code == 200
    r = client.get("/api/v1/files/content", headers=headers, params={"path": "notes/hello.txt"})
    assert r.status_code == 200
    assert r.json()["content"] == "Namaste Lumora"

    # Traversal and outside absolute path are blocked with 403
    trav = client.get(
        "/api/v1/files/content", headers=headers, params={"path": "../outside/secret.txt"}
    )
    assert trav.status_code == 403
    ext = client.get(
        "/api/v1/files/content", headers=headers, params={"path": str(outside / "secret.txt")}
    )
    assert ext.status_code == 403


def test_idempotency_and_stale_version_conflict(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = {**api_env["headers"], "Idempotency-Key": "idem-task-1"}

    r1 = client.post(
        "/api/v1/tasks",
        headers=headers,
        json={"title": "Import calendar", "priority": 1},
    )
    assert r1.status_code == 201
    task_id = r1.json()["id"]

    # Replaying identical request returns cached response without creating a 2nd task
    r2 = client.post(
        "/api/v1/tasks",
        headers=headers,
        json={"title": "Import calendar", "priority": 1},
    )
    assert r2.status_code == 201
    assert r2.json()["id"] == task_id
    assert len(client.get("/api/v1/tasks", headers=api_env["headers"]).json()) == 1

    # Reusing same Idempotency-Key with a different payload returns 409
    r3 = client.post(
        "/api/v1/tasks",
        headers=headers,
        json={"title": "Different payload", "priority": 2},
    )
    assert r3.status_code == 409

    # Update to v2, then try stale v1 update with on_conflict='raise' -> 409
    up1 = client.patch(
        f"/api/v1/tasks/{task_id}",
        headers=api_env["headers"],
        json={"expected_version": 1, "status": "completed"},
    )
    assert up1.status_code == 200
    assert up1.json()["record"]["version"] == 2

    stale = client.patch(
        f"/api/v1/tasks/{task_id}",
        headers=api_env["headers"],
        json={"expected_version": 1, "status": "in_progress", "on_conflict": "raise"},
    )
    assert stale.status_code == 409


def test_recurring_events_dst_exceptions_and_clash_hints(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = api_env["headers"]

    # Weekly 09:00 America/New_York across March 8, 2026 DST spring-forward!
    ev = client.post(
        "/api/v1/events",
        headers=headers,
        json={
            "title": "Weekly Standup",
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
    keys = [o["occurrence_key"] for o in occs]
    assert keys == ["2026-03-01", "2026-03-08", "2026-03-22"]  # 2026-03-15 skipped!
    assert occs[1]["title"] == "Moved Standup"
    assert occs[1]["is_override"] is True
    # 2026-03-22 stays 09:00 local wall-clock time (-04:00 EDT) across DST
    assert occs[2]["start_at"].startswith("2026-03-22T09:00:00-04:00")

    # Creating an overlapping event returns a clash hint
    clash_ev = client.post(
        "/api/v1/events",
        headers=headers,
        json={
            "title": "Dentist",
            "timezone": "America/New_York",
            "start_at": "2026-03-22T09:15:00-04:00",
            "end_at": "2026-03-22T09:45:00-04:00",
        },
    )
    assert clash_ev.status_code == 201
    assert len(clash_ev.json()["clash_hints"]) == 1


def test_rate_limit_size_limit_hooks_and_observability(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    headers = api_env["headers"]
    obs: ObservabilitySystem = api_env["obs"]
    mgr: SettingsManager = api_env["mgr"]

    # Payload too large -> 413
    big = client.post(
        "/api/v1/notes",
        headers=headers,
        json={"title": "Big", "content": "x" * 5000},
    )
    assert big.status_code == 413

    # Correlated observability run
    resp = client.post(
        "/api/v1/tasks",
        headers={**headers, "X-Request-ID": "req-aisha-001"},
        json={"title": "Hook test task"},
    )
    assert resp.status_code == 201
    assert resp.headers["X-Request-ID"] == "req-aisha-001"
    run = obs.load_run("req-aisha-001")
    assert run is not None
    assert run["summary"]["status"] == "succeeded"

    # Hook delivery recorded and visible via /api/v1/hooks
    deliveries = client.get("/api/v1/hooks", headers=headers).json()
    assert any(d["event_type"] == "task.created" for d in deliveries)

    # Rate limit -> 429 (hot-reload rate_limit_per_minute via M1 SettingsManager!)
    mgr.reload(
        environ={
            "ASSISTANT_DATA_DIR": str(api_env["data_dir"]),
            "ASSISTANT_API_TOKEN": "test-local-token-123",
        },
        run_overrides={
            "allowed_workspaces": [api_env["workspace"]],
            "max_request_bytes": 4096,
            "rate_limit_per_minute": 2,
        },
    )
    # Previous calls already filled recent window > 2
    limited = client.get("/api/v1/tasks", headers=headers)
    assert limited.status_code == 429
