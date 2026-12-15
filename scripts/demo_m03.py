"""Repeatable offline Milestone 3 demonstration script."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from assistant.api import create_app
from assistant.core.config import SettingsManager, load_settings
from assistant.core.logging import SecretScrubber
from assistant.core.observability import ObservabilitySystem
from assistant.data import AssistantStore, DatabaseManager
from assistant.services import EventHookBus


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        workspace = root / "allowed_workspace"
        workspace.mkdir()

        settings = load_settings(
            env_file=None,
            environ={
                "ASSISTANT_DATA_DIR": str(root / "data"),
                "ASSISTANT_API_TOKEN": "demo-local-token",
            },
            run_overrides={"allowed_workspaces": [workspace]},
        )
        mgr = SettingsManager(settings)
        scrubber = SecretScrubber(["demo-local-token"])
        obs = ObservabilitySystem(settings.observability_dir, scrubber=scrubber)
        db = DatabaseManager(settings.resolved_data_dir / settings.db_filename)
        try:
            store = AssistantStore(db, observability=obs)
            hooks = EventHookBus(store)
            hooks.register("demo_hook", lambda ev, p: print(f"   [Hook] {ev}: {p}"))

            app = create_app(mgr, store, hooks=hooks, observability=obs, scrubber=scrubber)
            client = TestClient(app)
            headers = {"Authorization": "Bearer demo-local-token", "X-Request-ID": "demo-m03-req"}

            print("1. Creating task with Idempotency-Key...")
            r1 = client.post(
                "/api/v1/tasks",
                headers={**headers, "Idempotency-Key": "demo-key-1"},
                json={"title": "Review Lumora Beacon schedule", "priority": 1},
            )
            print("   Created:", r1.status_code, r1.json()["id"])

            print("2. Testing workspace boundary (blocking ../secret.txt)...")
            blocked = client.get(
                "/api/v1/files/content", headers=headers, params={"path": "../secret.txt"}
            )
            print("   Blocked traversal:", blocked.status_code, blocked.json()["code"])

            print("3. Writing & reading file inside allowed workspace...")
            client.post(
                "/api/v1/files",
                headers=headers,
                json={"path": "brief.txt", "content": "Meera Iyer M3 check"},
            )
            read_back = client.get(
                "/api/v1/files/content", headers=headers, params={"path": "brief.txt"}
            )
            print("   Read back:", read_back.json()["content"])

            print("4. Checking M1 observability trace for request ID 'demo-m03-req'...")
            print("   Recorded runs:", len(obs.list_runs()))
        finally:
            db.dispose()


if __name__ == "__main__":
    main()
