"""Offline tests for Milestone 4: Concurrency, Streaming, Jobs, Schedules, Uploads & Cache."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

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
from assistant.jobs import (
    CacheService,
    JobQueueService,
    LiveProgressFeed,
    SchedulerService,
    UploadService,
)
from assistant.observability import RunTracker
from assistant.services import WorkspaceBoundary


@pytest.fixture()
def m4_env(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    db_path = tmp_path / "data" / "assistant.db"
    upgrade_db(db_path)

    env = {
        "ASSISTANT_DATA_DIR": str(tmp_path / "data"),
        "ASSISTANT_API_TOKEN": "m4-test-token",
        "ASSISTANT_ALLOWED_WORKSPACES": str(workspace),
        "ASSISTANT_MAX_CONCURRENT_JOBS": "2",
        "ASSISTANT_MAX_UPLOAD_BYTES": "1024",
    }
    settings = Settings.from_sources(environ=env)
    mgr = SettingsManager(settings, environ=env)
    tracker = RunTracker(settings)
    engine = create_database_engine(db_path)
    sessions = create_session_factory(engine)
    repo = AssistantRepository(sessions)
    feed = LiveProgressFeed()
    queue = JobQueueService(sessions, mgr, feed, tracker)
    sched = SchedulerService(sessions, queue, feed)
    boundary = WorkspaceBoundary(settings.allowed_workspaces)
    uploads = UploadService(sessions, boundary, mgr, feed)
    cache = CacheService(sessions)

    app = create_app(
        mgr,
        repo,
        db_path=db_path,
        tracker=tracker,
        feed=feed,
        job_queue=queue,
        scheduler=sched,
        uploads=uploads,
        cache=cache,
    )
    client = TestClient(app)
    headers = {"Authorization": "Bearer m4-test-token"}

    yield {
        "client": client,
        "headers": headers,
        "workspace": workspace,
        "db_path": db_path,
        "mgr": mgr,
        "tracker": tracker,
        "repo": repo,
        "queue": queue,
        "sched": sched,
        "feed": feed,
    }
    asyncio.run(engine.dispose())


def test_concurrency_limit_and_responsive_endpoints(m4_env: dict) -> None:
    queue: JobQueueService = m4_env["queue"]
    client: TestClient = m4_env["client"]
    active = 0
    peak = 0

    async def _slow_work(jid: str, _p: dict, _step) -> dict:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.05)
        active -= 1
        return {"ok": jid}

    queue.register_handler("slow_work", _slow_work)

    async def _run_burst():
        for i in range(4):
            await queue.enqueue("slow_work", {"i": i}, priority=i + 1)
        # Ensure fast endpoint stays responsive alongside background burst
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        results = await queue.run_pending_once()
        assert len(results) == 4

    asyncio.run(_run_burst())
    assert peak == 2  # Enforced max_concurrent_jobs=2


def test_streaming_sse_and_websocket_with_cancel(m4_env: dict) -> None:
    client: TestClient = m4_env["client"]
    headers = m4_env["headers"]

    # SSE stream delivers chunks bit by bit
    with client.stream(
        "GET",
        "/api/v1/stream/text",
        headers=headers,
        params={"prompt": "alpha beta gamma", "chunks": 4, "delay_ms": 0},
    ) as resp:
        assert resp.status_code == 200
        lines = [line for line in resp.iter_lines() if line.startswith("data: ")]
    assert len(lines) == 4
    assert json.loads(lines[-1].removeprefix("data: "))["done"] is True

    # WebSocket client can stop streaming mid-way
    with client.websocket_connect("/api/v1/ws/stream?token=m4-test-token") as ws:
        ws.send_json({"prompt": "one two three", "chunks": 10, "delay_ms": 50})
        first = ws.receive_json()
        assert first["index"] == 0
        ws.send_json({"action": "stop"})
        # Drain until stopped confirmation arrives
        msgs = [ws.receive_json()]
        while not msgs[-1].get("stopped"):
            msgs.append(ws.receive_json())
        assert msgs[-1]["stopped"] is True


def test_persistent_queue_priority_backoff_dead_letter_and_restart(m4_env: dict) -> None:
    db_path: Path = m4_env["db_path"]
    mgr: SettingsManager = m4_env["mgr"]
    tracker: RunTracker = m4_env["tracker"]
    feed: LiveProgressFeed = m4_env["feed"]

    # 1. Priority + restart recovery with a fresh engine
    eng1 = create_database_engine(db_path)
    q1 = JobQueueService(create_session_factory(eng1), mgr, feed, tracker)
    order: list[str] = []

    async def _prep():
        low = await q1.enqueue("reminder", {"message": "low"}, priority=8)
        high = await q1.enqueue("reminder", {"message": "high"}, priority=1)
        # Simulate crash while low was 'running'
        from sqlalchemy import update
        from assistant.db.models import BackgroundJobRow

        async with q1._sessions() as sess:
            await sess.execute(
                update(BackgroundJobRow).where(BackgroundJobRow.id == low["id"]).values(status="running")
            )
            await sess.commit()
        return low["id"], high["id"]

    low_id, high_id = asyncio.run(_prep())
    asyncio.run(eng1.dispose())

    eng2 = create_database_engine(db_path)
    q2 = JobQueueService(create_session_factory(eng2), mgr, feed, tracker)

    async def _track_reminder(_jid: str, payload: dict, _step) -> dict:
        order.append(payload["message"])
        return {"ok": True}

    async def _always_fail(_jid: str, _p: dict, _step) -> dict:
        raise RuntimeError("boom")

    q2.register_handler("reminder", _track_reminder)
    q2.register_handler("poison", _always_fail)

    async def _run_all():
        recovered = await q2.recover_interrupted()
        assert recovered == 1
        await q2.run_pending_once()
        assert order == ["high", "low"]

        # Exponential backoff (5s -> 10s) and dead_letter on 3rd failure
        await q2.enqueue("poison", {}, max_attempts=3, backoff_seconds=5.0)
        t0 = datetime.now(timezone.utc) + timedelta(seconds=1)
        r1 = (await q2.run_pending_once(as_of=t0))[0]
        assert r1["status"] == "pending" and r1["attempts"] == 1

        # Too early (2s later < 5s backoff) -> not picked up yet
        assert await q2.run_pending_once(as_of=t0 + timedelta(seconds=2)) == []

        r2 = (await q2.run_pending_once(as_of=t0 + timedelta(seconds=5)))[0]
        assert r2["status"] == "pending" and r2["attempts"] == 2

        r3 = (await q2.run_pending_once(as_of=t0 + timedelta(seconds=15)))[0]
        assert r3["status"] == "dead_letter"
        assert r3["attempts"] == 3
        assert "boom" in (r3["last_error"] or "")

    asyncio.run(_run_all())
    asyncio.run(eng2.dispose())

    # All 3 retry attempts were logged to M1 RunTracker
    failed_runs = [r for r in tracker.list_runs(limit=20) if r["status"] == "failed"]
    assert len(failed_runs) >= 3


def test_schedules_missed_policies_and_dst(m4_env: dict) -> None:
    sched: SchedulerService = m4_env["sched"]
    ny = ZoneInfo("America/New_York")
    # Missed 3 days across March 8, 2026 DST spring-forward!
    start = datetime(2026, 3, 7, 8, 0, tzinfo=ny)
    catch_up_at = datetime(2026, 3, 9, 10, 0, tzinfo=ny)

    async def _run():
        await sched.create_schedule(
            name="RunLate Reminder",
            job_type="reminder",
            timezone_name="America/New_York",
            freq="daily",
            missed_policy="run_late",
            next_run_at=start,
        )
        first_schedule = next(s for s in await sched.list_schedules() if s["name"] == "RunLate Reminder")
        changed = await sched.update_schedule(first_schedule["id"], name="Renamed reminder")
        assert changed["name"] == "Renamed reminder" and changed["is_active"] is True
        pause = await sched.update_schedule(first_schedule["id"], is_active=False)
        assert pause["is_active"] is False
        await sched.update_schedule(first_schedule["id"], is_active=True)
        await sched.create_schedule(
            name="Drop Ping",
            job_type="reminder",
            timezone_name="America/New_York",
            freq="daily",
            missed_policy="drop",
            next_run_at=start,
        )
        await sched.create_schedule(
            name="Merge Briefing",
            job_type="daily_briefing",
            timezone_name="America/New_York",
            freq="daily",
            missed_policy="merge",
            next_run_at=start,
        )
        res = await sched.tick(as_of=catch_up_at)
        # 3 run_late + 0 dropped + 1 merged = 4 jobs
        assert res["enqueued_count"] == 4
        assert res["dropped"] == 3
        assert res["merged"] == 2
        merged_job = [j for j in res["jobs"] if j["job_type"] == "daily_briefing"][0]
        assert merged_job["payload"]["merged_count"] == 3

        # Next schedule run after DST stays at 08:00 AM EDT (-04:00)
        schedules = await sched.list_schedules()
        next_local = datetime.fromisoformat(schedules[0]["next_run_at"]).astimezone(ny)
        assert next_local.hour == 8

    asyncio.run(_run())


def test_resumable_upload_safety_cancel_feed_and_cache(m4_env: dict) -> None:
    client: TestClient = m4_env["client"]
    headers = m4_env["headers"]

    abort_upload = client.post("/api/v1/uploads/init", headers=headers,
        json={"filename": "abort.txt", "total_bytes": 20, "target_rel_path": "imports/abort.txt"}).json()
    aborted = client.post(f"/api/v1/uploads/{abort_upload['id']}/cancel", headers=headers)
    assert aborted.status_code == 200 and aborted.json()["status"] == "cancelled"
    assert client.get(f"/api/v1/uploads/{abort_upload['id']}", headers=headers).json()["status"] == "cancelled"
    workspace: Path = m4_env["workspace"]

    # 1. Resumable upload across 2 chunks + auto-import + cancel
    payload = b"Hello Lumora!"
    init = client.post(
        "/api/v1/uploads/init",
        headers=headers,
        json={"filename": "notes.txt", "total_bytes": len(payload), "target_rel_path": "imports/notes.txt"},
    )
    assert init.status_code == 201
    uid = init.json()["id"]

    c1 = client.put(f"/api/v1/uploads/{uid}/chunk?offset=0", headers=headers, content=payload[:5])
    assert c1.status_code == 200 and c1.json()["received_bytes"] == 5

    # Resume remaining bytes from offset=5
    c2 = client.put(f"/api/v1/uploads/{uid}/chunk?offset=5", headers=headers, content=payload[5:])
    assert c2.status_code == 200 and c2.json()["received_bytes"] == len(payload)

    fin = client.post(f"/api/v1/uploads/{uid}/finalize?auto_import=true", headers=headers)
    assert fin.status_code == 200
    assert (workspace / "imports" / "notes.txt").read_bytes() == payload
    job_id = fin.json()["import_job_id"]

    # User cancels long import cleanly
    cancelled = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"

    # 2. Spoofed executable disguised as .pdf is rejected safely
    bad_pdf = b"MZ\x90\x00not-really-a-pdf"
    bad_init = client.post(
        "/api/v1/uploads/init",
        headers=headers,
        json={"filename": "fake.pdf", "total_bytes": len(bad_pdf), "target_rel_path": "imports/fake.pdf"},
    ).json()
    client.put(f"/api/v1/uploads/{bad_init['id']}/chunk?offset=0", headers=headers, content=bad_pdf)
    rej = client.post(f"/api/v1/uploads/{bad_init['id']}/finalize", headers=headers)
    assert rej.status_code == 400
    assert client.get(f"/api/v1/uploads/{bad_init['id']}", headers=headers).json()["status"] == "rejected"
    assert not (workspace / "imports" / "fake.pdf").exists()

    # 3. Single live feed contains both upload and job events
    feed_items = client.get("/api/v1/feed/history", headers=headers).json()
    assert {"upload", "job"}.issubset({item["kind"] for item in feed_items})

    # 4. Invalidation-safe cache on /api/v1/briefing
    b1 = client.get("/api/v1/briefing", headers=headers).json()
    assert b1["cached"] is False
    b2 = client.get("/api/v1/briefing", headers=headers).json()
    assert b2["cached"] is True

    # Creating a task invalidates the briefing cache automatically
    client.post("/api/v1/tasks", headers=headers, json={"title": "Invalidate cache"})
    b3 = client.get("/api/v1/briefing", headers=headers).json()
    assert b3["cached"] is False and b3["open_tasks"] == 1
