from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from assistant.api import create_app
from assistant.config import Settings, SettingsManager
from assistant.db import (
    AssistantRepository,
    create_database_engine,
    create_session_factory,
    upgrade_db,
)
from assistant.llm import AssistantOrchestrator, LLMGateway, ModelRegistryService
from assistant.logging_setup import configure_logging
from assistant.services import CalendarService, EventHookBus, NoteService, TaskService


class ScriptedChatModel(BaseChatModel):
    outcomes: list[AIMessage]
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted-m6-m7"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        idx = min(self.calls, len(self.outcomes) - 1)
        self.calls += 1
        return ChatResult(generations=[ChatGeneration(message=self.outcomes[idx])])


def _build_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    data_dir = tmp_path / "data"
    ws = data_dir / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "assistant.db"
    upgrade_db(db_path)

    settings = Settings.from_sources(
        overrides={
            "data_dir": data_dir,
            "allowed_workspaces": (ws,),
            "api_token": "proto-token",
            "llm_retry_backoff_seconds": 0.0,
            "llm_retry_count": 0,
        }
    )
    configure_logging(settings)
    mgr = SettingsManager(settings)
    engine = create_database_engine(db_path)
    sessions = create_session_factory(engine)
    repo = AssistantRepository(sessions)
    hooks = EventHookBus(repo)
    registry = ModelRegistryService(sessions, mgr)
    gateway = LLMGateway(sessions, mgr, registry)
    orch = AssistantOrchestrator(
        gateway, repo, CalendarService(repo, hooks), TaskService(repo, hooks), NoteService(repo)
    )
    app = create_app(
        mgr,
        repo,
        db_path=db_path,
        hooks=hooks,
        model_registry=registry,
        llm_gateway=gateway,
        orchestrator=orch,
    )
    return {
        "client": TestClient(app),
        "headers": {"Authorization": "Bearer proto-token"},
        "ws": ws,
        "tmp_path": tmp_path,
        "mgr": mgr,
        "db_path": db_path,
        "engine": engine,
        "sessions": sessions,
        "repo": repo,
        "registry": registry,
        "gateway": gateway,
    }


def test_m6_rag_incremental_boundary_citations_contradictions_and_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _build_env(tmp_path, monkeypatch)
    ws: Path = env["ws"]
    client: TestClient = env["client"]
    headers: dict[str, str] = env["headers"]

    outside_dir = tmp_path / "forbidden_accountant"
    outside_dir.mkdir()
    (outside_dir / "secrets.txt").write_text("Top secret salary data 999999", encoding="utf-8")

    (ws / "orion_v1.md").write_text(
        "Orion warehouse cutover vendor cap is 45,000 INR approved for March.",
        encoding="utf-8",
    )
    (ws / "orion_v2.md").write_text(
        "Orion warehouse cutover vendor cap updated to 60,000 INR for March.",
        encoding="utf-8",
    )

    try:
        asyncio.run(env["registry"].seed_defaults())
        asyncio.run(env["registry"].set_default_model("mock:echo-mini"))

        # 1. Boundary rejects folder outside allowed workspace
        forbidden_resp = client.post(
            "/api/v1/rag/index", json={"folder": str(outside_dir)}, headers=headers
        )
        assert forbidden_resp.status_code == 403

        # 2. First index writes both files; second index skips unchanged files
        idx1 = client.post("/api/v1/rag/index", json={"folder": "."}, headers=headers)
        assert idx1.status_code == 200
        assert idx1.json()["indexed_files"] == 2
        assert idx1.json()["skipped_unchanged"] == 0

        idx2 = client.post("/api/v1/rag/index", json={"folder": "."}, headers=headers)
        assert idx2.status_code == 200
        assert idx2.json()["indexed_files"] == 0
        assert idx2.json()["skipped_unchanged"] == 2

        # 3. Ask returns cited hybrid scores + contradiction warning across versions
        ask_resp = client.post(
            "/api/v1/rag/ask",
            json={"question": "What is the Orion warehouse vendor cap?"},
            headers=headers,
        )
        assert ask_resp.status_code == 200
        data = ask_resp.json()
        assert data["found"] is True
        assert len(data["sources"]) == 2
        assert data["contradictions"]

        # 4. Deleting a file removes its chunks on incremental re-index
        (ws / "orion_v1.md").unlink()
        idx3 = client.post("/api/v1/rag/index", json={"folder": "."}, headers=headers)
        assert idx3.status_code == 200
        assert idx3.json()["removed_files"] == 1

        # 5. Unrelated question produces honest unknown response with no hallucination
        unknown_resp = client.post(
            "/api/v1/rag/ask",
            json={"question": "What is the orbital velocity of Neptune nitrogen clouds?"},
            headers=headers,
        )
        assert unknown_resp.status_code == 200
        assert unknown_resp.json()["found"] is False
        assert unknown_resp.json()["sources"] == []
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_meeting_workflow_checkpoints_idempotent_tasks_and_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _build_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    headers: dict[str, str] = env["headers"]

    fake = ScriptedChatModel(
        outcomes=[
            # First extract omits owner -> critique catches it and triggers 1 self-revision
            AIMessage(
                content=(
                    '{"summary": "Discussed Orion cutover.", "speakers": ["Meera", "Raj"], '
                    '"action_items": [{"title": "Send vendor checklist", "owner": "Unassigned"}]}'
                ),
                usage_metadata={"input_tokens": 20, "output_tokens": 15, "total_tokens": 35},
            ),
            # Revised extract supplies owner -> approved -> creates task
            AIMessage(
                content=(
                    '{"summary": "Discussed Orion cutover.", "speakers": ["Meera", "Raj"], '
                    '"action_items": [{"title": "Send vendor checklist", "owner": "Raj"}]}'
                ),
                usage_metadata={"input_tokens": 22, "output_tokens": 16, "total_tokens": 38},
            ),
            # Re-run extracts same action item -> TaskService skips duplicate creation
            AIMessage(
                content=(
                    '{"summary": "Discussed Orion cutover.", "speakers": ["Meera", "Raj"], '
                    '"action_items": [{"title": "Send vendor checklist", "owner": "Raj"}]}'
                ),
                usage_metadata={"input_tokens": 20, "output_tokens": 15, "total_tokens": 35},
            ),
        ]
    )

    try:
        asyncio.run(env["registry"].seed_defaults())
        env["registry"].register_mock_model("mock:echo-mini", fake)
        asyncio.run(env["registry"].set_default_model("mock:echo-mini"))

        transcript = "Meera: Let us finalize Orion.\nRaj: I will send the vendor checklist."
        r1 = client.post(
            "/api/v1/workflows/meeting-analyze",
            json={"thread_id": "thread-demo-1", "transcript": transcript},
            headers=headers,
        )
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["revisions"] == 1
        assert len(body1["created_tasks"]) == 1
        assert body1["created_tasks"][0]["title"] == "Send vendor checklist"

        # Re-running the same transcript avoids creating duplicate tasks
        r2 = client.post(
            "/api/v1/workflows/meeting-analyze",
            json={"thread_id": "thread-demo-2", "transcript": transcript},
            headers=headers,
        )
        assert r2.status_code == 200
        assert r2.json()["created_tasks"] == []
        assert "Send vendor checklist" in r2.json()["skipped_duplicates"]

        # Simulate server restart by building a brand-new FastAPI app on the same SQLite DB
        app_restarted = create_app(env["mgr"], env["repo"], db_path=env["db_path"])
        client2 = TestClient(app_restarted)
        hist = client2.get("/api/v1/workflows/runs/thread-demo-1", headers=headers)
        assert hist.status_code == 200
        assert len(hist.json()["checkpoints"]) >= 3

        # M7 Memory control: save, dedupe, flag conflict, explain ("why"), and forget
        m1 = client2.post(
            "/api/v1/memory-facts",
            json={"subject": "schedule_rule", "fact_text": "No Friday calls.", "source": "chat"},
            headers=headers,
        )
        assert m1.status_code == 201
        fact_id = m1.json()["fact"]["id"]

        m_dup = client2.post(
            "/api/v1/memory-facts",
            json={"subject": "schedule_rule", "fact_text": "No Friday calls.", "source": "chat"},
            headers=headers,
        )
        assert m_dup.status_code == 201
        assert m_dup.json()["action"] == "deduplicated"

        m_conf = client2.post(
            "/api/v1/memory-facts",
            json={"subject": "schedule_rule", "fact_text": "Friday morning calls are fine."},
            headers=headers,
        )
        assert m_conf.status_code == 201
        assert m_conf.json()["action"] == "stored_with_conflict"
        assert len(m_conf.json()["conflicts"]) == 1

        why = client2.get(f"/api/v1/memory-facts/{fact_id}/why", headers=headers)
        assert why.status_code == 200
        assert "chat" in why.json()["explanation"]

        deleted = client2.delete(f"/api/v1/memory-facts/{fact_id}", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client2.get(f"/api/v1/memory-facts/{fact_id}/why", headers=headers).status_code == 404
    finally:
        asyncio.run(env["engine"].dispose())
