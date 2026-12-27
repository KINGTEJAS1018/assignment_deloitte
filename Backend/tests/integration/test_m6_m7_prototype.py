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
    monkeypatch.delenv("AICP_API_KEY", raising=False)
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

        # Reopening the app reuses persisted vectors, and missing vectors repair on a normal index.
        import chromadb
        import hashlib
        collection = chromadb.PersistentClient(path=str(env["mgr"].current.data_dir / "chroma")).get_collection(
            "knowledge_" + hashlib.sha256(b"sentence-transformers/all-MiniLM-L6-v2").hexdigest()[:16])
        collection.delete(ids=collection.get()["ids"][:1])
        repair = client.post("/api/v1/rag/index", headers=headers, json={"folder": "."})
        assert repair.status_code == 200
        assert repair.json()["indexed_files"] == 1
        restarted = TestClient(create_app(env["mgr"], env["repo"], db_path=env["db_path"],
            model_registry=env["registry"], llm_gateway=env["gateway"]))
        persisted = restarted.post("/api/v1/rag/ask", headers=headers, json={"question": "Orion warehouse vendor cap"})
        assert persisted.status_code == 200
        assert len(persisted.json()["sources"]) == 2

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

        source = data["sources"][0]
        assert source["passage_id"]
        original = Path(source["path"]).read_text(encoding="utf-8")
        assert original[source["start_offset"]:source["end_offset"]] == source["content"]
        assert source["matches"]
        quality = {"cases": [{"question": "Orion warehouse vendor cap", "expected_sources": [str(ws / "orion_v2.md")]}]}
        assert client.put("/api/v1/rag/quality", headers=headers, json=quality).status_code == 200
        evaluated = client.post("/api/v1/rag/quality/run", headers=headers)
        assert evaluated.status_code == 200
        assert evaluated.json()["score"] == 1.0
        assert client.get("/api/v1/rag/quality/runs", headers=headers).json()["items"]
        broken = ws / "invalid.txt"
        broken.write_bytes(b"\xff\xfe")
        repaired = client.post("/api/v1/rag/index", headers=headers, json={"folder": ".", "repair": True})
        assert repaired.status_code == 200
        assert repaired.json()["failed_files"] == 1
        broken.unlink()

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
        removed = client.delete("/api/v1/workspaces", headers=headers, params={"path": str(ws)})
        assert removed.status_code == 200
        revoked = client.post("/api/v1/rag/ask", headers=headers, json={"question": "Orion vendor cap"})
        assert revoked.json()["sources"] == []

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

        # A separately submitted meeting has independent actions, even with identical text.
        r2 = client.post(
            "/api/v1/workflows/meeting-analyze",
            json={"thread_id": "thread-demo-2", "transcript": transcript},
            headers=headers,
        )
        assert r2.status_code == 200
        assert len(r2.json()["created_tasks"]) == 1
        assert r2.json()["created_tasks"][0]["id"] != body1["created_tasks"][0]["id"]

        # Simulate server restart by building a brand-new FastAPI app on the same SQLite DB
        app_restarted = create_app(env["mgr"], env["repo"], db_path=env["db_path"])
        client2 = TestClient(app_restarted)
        hist = client2.get("/api/v1/workflows/runs/thread-demo-1", headers=headers)
        assert hist.status_code == 200
        assert len(hist.json()["checkpoints"]) >= 3

        draft = client2.post("/api/v1/drafts/email", headers=headers,
                             json={"brief": "Send a <script>alert(1)</script> status update.",
                                   "model_id": "mock:echo-mini"})
        assert draft.status_code == 200
        assert draft.json()["sent"] is False
        assert "<script>" not in draft.json()["html"]
        assert "&lt;script&gt;" in draft.json()["html"]
        reopened = TestClient(create_app(env["mgr"], env["repo"], db_path=env["db_path"]))
        draft_id = draft.json()["id"]
        assert reopened.get(f"/api/v1/drafts/{draft_id}", headers=headers).json() == draft.json()
        download = reopened.get(f"/api/v1/drafts/{draft_id}/download", headers=headers)
        assert download.status_code == 200
        assert "attachment" in download.headers["content-disposition"]
        assert "sandbox" in download.headers["content-security-policy"]
        assert reopened.get(f"/api/v1/drafts/{draft_id}").status_code == 403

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

        found = client2.get("/api/v1/memory-facts/search", headers=headers,
                            params={"q": "Friday"})
        assert any(item["id"] == fact_id for item in found.json())
        edited = client2.patch(f"/api/v1/memory-facts/{fact_id}", headers=headers,
                               json={"expected_version": why.json()["version"],
                                     "fact_text": "No calls on Fridays."})
        assert edited.status_code == 200
        assert edited.json()["version"] == why.json()["version"] + 1
        stale = client2.patch(f"/api/v1/memory-facts/{fact_id}", headers=headers,
                              json={"expected_version": why.json()["version"],
                                    "fact_text": "Old edit"})
        assert stale.status_code == 409

        deleted = client2.delete(f"/api/v1/memory-facts/{fact_id}", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client2.get(f"/api/v1/memory-facts/{fact_id}/why", headers=headers).status_code == 404
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_resume_after_partial_side_effect_replay_branch_and_trends(tmp_path, monkeypatch):
    from assistant.services.records import TaskService
    from assistant.errors import ConflictError
    env = _build_env(tmp_path, monkeypatch)
    client, headers = env["client"], env["headers"]
    original = TaskService.create
    fired = False

    async def fail_after_create(self, **kwargs):
        nonlocal fired
        result = await original(self, **kwargs)
        if not fired and kwargs.get("changed_by") == "workflow:meeting":
            fired = True
            raise RuntimeError("Injected crash after first durable task")
        return result

    import json
    analysis = {"summary": "Budget decisions", "speakers": ["Alice"], "action_items": [
        {"title": "Send budget", "owner": "Alice"}, {"title": "Review forecast", "owner": "Alice"}]}
    env["registry"].register_mock_model("mock:echo-mini", ScriptedChatModel(outcomes=[AIMessage(content=json.dumps(analysis))]))
    try:
        monkeypatch.setattr(TaskService, "create", fail_after_create)
        with pytest.raises(RuntimeError, match="Injected crash"):
            client.post("/api/v1/workflows/meeting-analyze", headers=headers,
                json={"thread_id": "recover-me", "transcript": "Alice: Budget decisions", "model_id": "mock:echo-mini"})
        assert client.get("/api/v1/meetings/recover-me", headers=headers).json()["status"] == "failed"
        monkeypatch.setattr(TaskService, "create", original)
        restart = TestClient(create_app(env["mgr"], env["repo"], db_path=env["db_path"],
            model_registry=env["registry"], llm_gateway=env["gateway"]))
        resumed = restart.post("/api/v1/workflows/runs/recover-me/resume", headers=headers)
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["run"]["status"] == "completed"
        assert len(resumed.json()["linked_tasks"]) == 2
        tasks = restart.get("/api/v1/tasks", headers=headers).json()
        assert len(tasks) == 2
        assert len(resumed.json()["run"]["attempts"]) == 2
        assert restart.post("/api/v1/workflows/runs/recover-me/resume", headers=headers).status_code == 200
        assert len(restart.get("/api/v1/tasks", headers=headers).json()) == 2
        history = restart.get("/api/v1/workflows/runs/recover-me", headers=headers).json()
        checkpoint = next(c for c in history["checkpoints"] if c["next"] == ["create_tasks"])
        branch = restart.post("/api/v1/workflows/runs/recover-me/branch", headers=headers,
                              json={"checkpoint_id": checkpoint["checkpoint_id"]})
        assert branch.status_code == 200, branch.text
        assert branch.json()["run"]["parent_run_id"] == "recover-me"
        assert branch.json()["created_tasks"] == []
        assert len(restart.get("/api/v1/tasks", headers=headers).json()) == 2
        analysis["summary"] = "Revised budget"
        analysis["action_items"].append({"title": "Send revision", "owner": "Alice"})
        env["registry"].register_mock_model("mock:echo-mini", ScriptedChatModel(outcomes=[AIMessage(content=json.dumps(analysis))]))
        replay = restart.post("/api/v1/workflows/runs/recover-me/replay", headers=headers,
                              json={"transcript": "Alice: Revised budget"})
        assert replay.status_code == 200, replay.text
        assert len(restart.get("/api/v1/tasks", headers=headers).json()) == 3
        compared = restart.get("/api/v1/workflows/compare", headers=headers,
                               params={"left": "recover-me", "right": replay.json()["thread_id"]})
        assert "summary" in compared.json()["changed_fields"]
        trends = restart.get("/api/v1/meetings/trends", headers=headers).json()
        assert trends["meetings"] == 1
        assert trends["actions_by_owner"] == {"Alice": 2}
        assert restart.post("/api/v1/workflows/meeting-analyze", headers=headers,
            json={"thread_id": "recover-me", "transcript": "Duplicate"}).status_code == 409
        assert restart.post("/api/v1/workflows/runs/recover-me/branch", headers=headers,
            json={"checkpoint_id": "nonexistent"}).status_code == 404
        assert restart.post("/api/v1/workflows/runs/recover-me/resume").status_code == 403
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_structured_presentation_memory_history_and_transcript_boundary(tmp_path, monkeypatch):
    import json
    env = _build_env(tmp_path, monkeypatch)
    client, h = env["client"], env["headers"]
    try:
        slides = {"title": "Quarterly review", "slides": [{"title": "<script>alert(1)</script>",
                                                           "bullets": ["<img src=https://example.com>", "Revenue grew"]}]}
        env["registry"].register_mock_model("mock:echo-mini", ScriptedChatModel(outcomes=[AIMessage(content=json.dumps(slides))]))
        draft = client.post("/api/v1/drafts/presentation", headers=h,
                            json={"brief": "Quarterly review", "model_id": "mock:echo-mini"})
        assert draft.status_code == 200
        assert draft.json()["structure"] == slides
        assert "<section>" in draft.json()["html"]
        assert "<script>" not in draft.json()["html"]
        assert "<img " not in draft.json()["html"]
        assert len(client.get("/api/v1/drafts", headers=h).json()) == 1
        outside = tmp_path / "private.txt"
        outside.write_text("Private", encoding="utf-8")
        assert client.post("/api/v1/workflows/meeting-analyze", headers=h,
                           json={"transcript_path": str(outside)}).status_code == 403
        file = env["ws"] / "meeting.txt"
        file.write_text("Alice: Meeting", encoding="utf-8")
        env["registry"].register_mock_model("mock:echo-mini", ScriptedChatModel(outcomes=[AIMessage(content=json.dumps(
            {"summary": "Meeting", "speakers": ["Alice"], "action_items": []}))]))
        assert client.post("/api/v1/workflows/meeting-analyze", headers=h,
            json={"transcript_path": str(file), "model_id": "mock:echo-mini"}).status_code == 200
        body = {"subject": "schedule", "fact_text": "Avoid Fridays", "source": "meeting"}
        fact = client.post("/api/v1/memory-facts", headers=h, json=body).json()["fact"]
        fid = fact["id"]
        merged = client.post("/api/v1/memory-facts", headers=h, json={**body, "source": "user"}).json()["fact"]
        assert client.patch(f"/api/v1/memory-facts/{fid}", headers=h,
            json={"expected_version": merged["version"], "fact_text": "Avoid Mondays"}).status_code == 200
        events = client.get(f"/api/v1/memory-facts/{fid}/history", headers=h).json()["events"]
        assert [e["action"] for e in events] == ["created", "before_merge", "merged", "before_edit", "edited"]
        assert events[0]["source"] == "meeting"
        assert client.delete(f"/api/v1/memory-facts/{fid}", headers=h).status_code == 200
        restart = TestClient(create_app(env["mgr"], env["repo"], db_path=env["db_path"]))
        assert restart.get(f"/api/v1/memory-facts/{fid}/why", headers=h).status_code == 404
        assert not restart.get("/api/v1/memory-facts/search", headers=h, params={"q": "Avoid Mondays"}).json()
        history = restart.get(f"/api/v1/memory-facts/{fid}/history", headers=h).json()
        assert history["deleted"] and history["events"][-1]["action"] == "forgotten"
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_assistant_memory_uses_shared_history_and_normalization(tmp_path, monkeypatch):
    env = _build_env(tmp_path, monkeypatch)
    client, h = env["client"], env["headers"]
    try:
        for message in ("Remember keep answers short", "Remember KEEP   answers short"):
            response = client.post("/api/v1/assistants/chat", headers=h, json={
                "assistant": "personalised", "message": message, "model_id": "mock:echo-mini"})
            assert response.status_code == 200, response.text
        rows = client.get("/api/v1/memory-facts/search", headers=h, params={"q": "answers"}).json()
        assert len(rows) == 1
        assert rows[0]["version"] == 2
        history = client.get(f'/api/v1/memory-facts/{rows[0]["id"]}/history', headers=h).json()["events"]
        assert [event["action"] for event in history] == ["created", "before_merge", "merged"]
        assert history[0]["source"] == "assistant:personalised"
        conflict = client.post("/api/v1/assistants/chat", headers=h, json={
            "assistant": "personalised", "message": "Remember keep answers detailed", "model_id": "mock:echo-mini"})
        assert conflict.status_code == 200
        rows = client.get("/api/v1/memory-facts/search", headers=h, params={"q": "detailed"}).json()
        event = client.get(f'/api/v1/memory-facts/{rows[0]["id"]}/history', headers=h).json()["events"][0]
        assert event["action"] == "stored_with_conflict"
        assert len(event["detail"]["conflicts"]) == 1
        # Existing repository callers (including seed creation) use the same rules.
        saved = asyncio.run(env["repo"].create_memory_fact(subject="USER_PREFERENCE", fact_text="keep answers short", source="seed"))
        assert saved["version"] == 3
        assert len(client.get("/api/v1/memory-facts/search", headers=h, params={"q": "short"}).json()) == 1
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_memory_edits_recheck_duplicates_conflicts_and_rollback(tmp_path, monkeypatch):
    env = _build_env(tmp_path, monkeypatch)
    client, h = env["client"], env["headers"]
    try:
        a = client.post("/api/v1/memory-facts", headers=h, json={"subject": "schedule", "fact_text": "Avoid Friday"}).json()["fact"]
        b = client.post("/api/v1/memory-facts", headers=h, json={"subject": "other", "fact_text": "Allow Friday"}).json()["fact"]
        url = f'/api/v1/memory-facts/{b["id"]}'
        rejected = client.patch(url, headers=h, json={"expected_version": 1, "subject": " SCHEDULE ", "fact_text": "avoid   FRIDAY"})
        assert rejected.status_code == 409
        assert rejected.json()["details"]["duplicate_id"] == a["id"]
        assert client.get(url + "/why", headers=h).json()["version"] == 1
        assert len(client.get(url + "/history", headers=h).json()["events"]) == 1
        changed = client.patch(url, headers=h, json={"expected_version": 1, "subject": "schedule"})
        assert changed.status_code == 200
        assert changed.json()["action"] == "edited_with_conflict"
        assert changed.json()["conflicts"][0]["id"] == a["id"]
        history = client.get(url + "/history", headers=h).json()["events"]
        assert history[-1]["action"] == "edited_with_conflict"
        assert history[-1]["detail"]["conflicts"][0]["id"] == a["id"]
        unchanged = client.patch(url, headers=h, json={"expected_version": 2})
        assert unchanged.json()["action"] == "unchanged"
        assert len(client.get(url + "/history", headers=h).json()["events"]) == 3
        assert client.patch(url, headers=h, json={"expected_version": 1, "fact_text": "stale"}).status_code == 409
        assert client.patch(url, headers=h, json={"expected_version": 2, "fact_text": "   "}).status_code == 422
        assert client.delete(f'/api/v1/memory-facts/{a["id"]}', headers=h).status_code == 200
        changed = client.patch(url, headers=h, json={"expected_version": 2, "fact_text": "Avoid Friday"})
        assert changed.status_code == 200
        assert changed.json()["conflicts"] == []
        assert client.patch(f'/api/v1/memory-facts/{a["id"]}', headers=h,
            json={"expected_version": 2, "fact_text": "resurrect"}).status_code == 404
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_concurrent_memory_writers_serialize_and_stale_edits_fail(tmp_path, monkeypatch):
    from assistant.services.memory import MemoryControlService
    from assistant.errors import ConflictError
    env = _build_env(tmp_path, monkeypatch)
    async def scenario():
        # Independent service instances share database transactions, not a Python lock.
        a, b = MemoryControlService(env["sessions"]), MemoryControlService(env["sessions"])
        writes = await asyncio.gather(
            a.remember(subject="preferences", fact_text="Short answers", source="assistant"),
            b.remember(subject=" PREFERENCES ", fact_text="short  ANSWERS", source="user"))
        assert writes[0]["fact"]["id"] == writes[1]["fact"]["id"]
        fact_id = writes[0]["fact"]["id"]
        assert len(await a.search()) == 1
        outcomes = await asyncio.gather(
            a.edit(fact_id, expected_version=2, fact_text="First change"),
            b.edit(fact_id, expected_version=2, fact_text="Second change"), return_exceptions=True)
        assert sum(isinstance(item, ConflictError) for item in outcomes) == 1
        events = (await a.history(fact_id))["events"]
        assert [e["action"] for e in events] == ["created", "before_merge", "merged", "before_edit", "edited"]
        # Two facts concurrently edited to the same target also cannot duplicate it.
        c = (await a.remember(subject="different", fact_text="Other"))["fact"]
        outcomes = await asyncio.gather(
            a.edit(fact_id, expected_version=3, subject="target", fact_text="Same value"),
            b.edit(c["id"], expected_version=1, subject="TARGET", fact_text="same value"), return_exceptions=True)
        assert sum(isinstance(item, ConflictError) for item in outcomes) == 1
        assert len([r for r in await a.search() if r["subject"].casefold() == "target"]) == 1
    try:
        asyncio.run(scenario())
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_memory_event_failure_rolls_back_fact(tmp_path, monkeypatch):
    from assistant.services.memory import MemoryControlService
    env = _build_env(tmp_path, monkeypatch)
    async def scenario():
        service = MemoryControlService(env["sessions"])
        fact = (await service.remember(subject="preferences", fact_text="Original"))["fact"]
        original_event = service._event
        def fail_event(session, row, action, detail=None):
            original_event(session, row, action, detail)
            if action == "edited":
                raise RuntimeError("Injected history failure")
        monkeypatch.setattr(service, "_event", fail_event)
        with pytest.raises(RuntimeError, match="Injected history failure"):
            await service.edit(fact["id"], expected_version=1, fact_text="Changed")
        saved = (await service.search())[0]
        assert saved["fact_text"] == "Original"
        assert saved["version"] == 1
        assert [e["action"] for e in (await service.history(fact["id"]))["events"]] == ["created"]
    try:
        asyncio.run(scenario())
    finally:
        asyncio.run(env["engine"].dispose())


@pytest.mark.parametrize("kind,content", [("email", "not JSON"), ("email", "[]"),
    ("email", '{"subject":1,"body":"text"}'),
    ("presentation", '{"title":"Review","slides":[]}'),
    ("presentation", '{"title":"Review","slides":[{"title":"Slide","bullets":[1]}]}')])
def test_m7_invalid_provider_drafts_are_not_saved(tmp_path, monkeypatch, kind, content):
    from types import SimpleNamespace
    from assistant.workflows.drafts import DraftService
    from assistant.errors import AssistantError
    env = _build_env(tmp_path, monkeypatch)
    async def invoke(*args, **kwargs):
        return SimpleNamespace(message=AIMessage(content=content), provider="openai")
    async def scenario():
        service = DraftService(SimpleNamespace(invoke=invoke), env["sessions"])
        with pytest.raises(AssistantError) as caught:
            await service.create(kind, "Review brief")
        assert caught.value.code == "invalid_draft"
        assert await service.list() == []
    try:
        asyncio.run(scenario())
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_meeting_identity_all_checkpoint_branches_and_deleted_tasks(tmp_path, monkeypatch):
    import json
    env = _build_env(tmp_path, monkeypatch)
    client, h = env["client"], env["headers"]
    analysis = {"summary": "Review", "speakers": ["Alice", "Bob"], "action_items": [
        {"title": "Send report", "owner": "Alice"}, {"title": "Send report", "owner": "Bob"}]}
    env["registry"].register_mock_model("mock:echo-mini", ScriptedChatModel(outcomes=[AIMessage(content=json.dumps(analysis))]))
    try:
        original = client.post("/api/v1/workflows/meeting-analyze", headers=h,
            json={"thread_id": "identity", "transcript": "Alice: Review", "model_id": "mock:echo-mini"}).json()
        ids = {t["id"] for t in original["created_tasks"]}
        assert len(ids) == 2
        history = client.get("/api/v1/workflows/runs/identity", headers=h).json()
        checkpoints = [c for c in history["checkpoints"] if c["step"] >= 0]
        assert {tuple(c["next"]) for c in checkpoints} >= {("extract",), ("critique",), ("create_tasks",), ()}
        for checkpoint in checkpoints:
            response = client.post("/api/v1/workflows/runs/identity/branch", headers=h,
                json={"checkpoint_id": checkpoint["checkpoint_id"]})
            assert response.status_code == 200, response.text
            assert {t["id"] for t in response.json()["linked_tasks"]} == ids
        first = original["created_tasks"][0]
        asyncio.run(env["repo"].update_task(first["id"], expected_version=1, title="Renamed by user"))
        asyncio.run(env["repo"].soft_delete_task(original["created_tasks"][1]["id"]))
        replay = client.post("/api/v1/workflows/runs/identity/replay", headers=h, json={})
        assert replay.status_code == 200, replay.text
        assert replay.json()["created_tasks"] == []
        assert {t["id"] for t in replay.json()["linked_tasks"]} == ids
        assert any(t["deleted_at"] for t in replay.json()["linked_tasks"])
        independent = client.post("/api/v1/workflows/meeting-analyze", headers=h,
            json={"thread_id": "separate", "transcript": "Alice: Review", "model_id": "mock:echo-mini"})
        assert independent.status_code == 200
        assert ids.isdisjoint(t["id"] for t in independent.json()["created_tasks"])
    finally:
        asyncio.run(env["engine"].dispose())


def test_m7_concurrent_run_ids_and_queued_cancellation(tmp_path, monkeypatch):
    from assistant.workflows.runs import MeetingRunService
    from assistant.errors import ConflictError
    from types import SimpleNamespace
    env = _build_env(tmp_path, monkeypatch)
    async def scenario():
        class Graph:
            async def aget_state(self, config):
                return SimpleNamespace(values={}, next=())
        entered, release = asyncio.Event(), asyncio.Event()
        async def analyze(**kwargs):
            entered.set()
            await release.wait()
            return {"thread_id": kwargs["thread_id"], "summary": "Done"}
        service = MeetingRunService(env["sessions"], SimpleNamespace(_graph=Graph(), analyze=analyze))
        first = asyncio.create_task(service.start("Meeting", thread_id="active"))
        await entered.wait()
        with pytest.raises(ConflictError):
            await service.resume("active")
        with pytest.raises(ConflictError):
            await service.start("Meeting", thread_id="active")
        queued = asyncio.create_task(service.start("Other", thread_id="queued"))
        for _ in range(1000):
            if "queued" in service._active:
                break
            await asyncio.sleep(.001)
        assert "queued" in service._active
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
        assert (await service.get("queued"))["status"] == "interrupted"
        assert (await service.get("queued"))["attempts"] == []
        release.set()
        await first
        resumed = await service.resume("queued")
        assert resumed["run"]["status"] == "completed"
        assert "error_type" not in resumed["run"]
        outcomes = await asyncio.gather(service.start("Race", thread_id="race"),
            service.start("Race", thread_id="race"), return_exceptions=True)
        assert sum(isinstance(item, ConflictError) for item in outcomes) == 1
    try:
        asyncio.run(scenario())
    finally:
        asyncio.run(env["engine"].dispose())
