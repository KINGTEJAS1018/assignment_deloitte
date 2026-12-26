from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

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
    """Deterministic fake LangChain BaseChatModel for offline M5 testing."""

    name_label: str = "scripted"
    outcomes: list[Any]
    seen_prompts: list[list[dict[str, str]]] = []
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return f"scripted-{self.name_label}"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedChatModel":
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.seen_prompts.append(
            [{"type": m.type, "content": str(m.content)} for m in messages]
        )
        idx = min(self.calls, len(self.outcomes) - 1)
        self.calls += 1
        outcome = self.outcomes[idx]
        if callable(outcome):
            outcome = outcome(messages)
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, AIMessage)
        return ChatResult(generations=[ChatGeneration(message=outcome)])


class StreamingChatModel(ScriptedChatModel):
    """Offline model that emits two independently observable assistant chunks."""

    async def _astream(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any):
        yield ChatGenerationChunk(message=AIMessageChunk(content="A streamed "))
        await asyncio.sleep(0.01)
        yield ChatGenerationChunk(message=AIMessageChunk(content="assistant reply."))


def _build_m5_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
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
            "api_token": "m5-test-token",
            "llm_retry_backoff_seconds": 0.0,
            "llm_retry_count": 2,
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
        gateway,
        repo,
        CalendarService(repo, hooks),
        TaskService(repo, hooks),
        NoteService(repo),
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
    client = TestClient(app)
    headers = {"Authorization": "Bearer m5-test-token"}
    return {
        "client": client,
        "headers": headers,
        "data_dir": data_dir,
        "db_path": db_path,
        "mgr": mgr,
        "engine": engine,
        "sessions": sessions,
        "repo": repo,
        "registry": registry,
        "gateway": gateway,
    }


def test_default_model_validation_warnings_and_no_secret_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _build_m5_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    h = env["headers"]
    try:
        # Missing AICP_API_KEY blocks switching default to anthropic/claude-haiku-5-5
        blocked = client.put(
            "/api/v1/llm/default-model",
            headers=h,
            json={"model_id": "anthropic/claude-haiku-5-5"},
        )
        assert blocked.status_code == 400
        assert blocked.json()["code"] == "model_unavailable"

        # Disabled model also blocks default switch
        client.post(
            "/api/v1/llm/models",
            headers=h,
            json={
                "id": "mock:disabled",
                "provider": "mock",
                "model_name": "disabled",
                "is_enabled": False,
            },
        )
        blocked2 = client.put("/api/v1/llm/default-model", headers=h, json={"model_id": "mock:disabled"})
        assert blocked2.status_code == 400

        # Setting AICP_API_KEY unlocks haiku-5-5; upgrading to stronger/costlier model emits warnings
        secret = "sk-ant-test-super-secret-value-12345"
        monkeypatch.setenv("AICP_API_KEY", secret)
        haiku_switch = client.put(
            "/api/v1/llm/default-model",
            headers=h,
            json={"model_id": "anthropic/claude-haiku-5-5"},
        )
        assert haiku_switch.status_code == 200

        client.post(
            "/api/v1/llm/models",
            headers=h,
            json={
                "id": "mock:strong-pro",
                "provider": "mock",
                "model_name": "strong-pro",
                "tier": 3,
                "input_cost_per_1k": 0.005,
                "output_cost_per_1k": 0.02,
                "api_key_env_var": "",
                "is_enabled": True,
            },
        )
        switched = client.put("/api/v1/llm/default-model", headers=h, json={"model_id": "mock:strong-pro"})
        assert switched.status_code == 200
        warnings = switched.json()["warnings"]
        assert any("stronger" in w for w in warnings)
        assert any("more expensive" in w for w in warnings)

        # Ensure secret never leaks in /system/info or /llm/models
        info_txt = client.get("/api/v1/system/info", headers=h).text
        models_txt = client.get("/api/v1/llm/models", headers=h).text
        assert secret not in info_txt
        assert secret not in models_txt
    finally:
        asyncio.run(env["engine"].dispose())


def test_retries_cross_provider_fallback_cost_and_exhausted_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _build_m5_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    h = env["headers"]
    registry: ModelRegistryService = env["registry"]
    secret = "sk-ant-test-super-secret-value-98765"
    monkeypatch.setenv("AICP_API_KEY", secret)

    try:
        failing_haiku = ScriptedChatModel(
            name_label="fail-haiku",
            outcomes=[TimeoutError(f"upstream timed out using key {secret}")],
        )
        good_fallback = ScriptedChatModel(
            name_label="good-fallback",
            outcomes=[
                AIMessage(
                    content="Recovered via fallback.",
                    usage_metadata={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
                )
            ],
        )
        registry.register_mock_model("anthropic/claude-haiku-5-5", failing_haiku)
        registry.register_mock_model("mock:echo-mini", good_fallback)

        patch = client.patch(
            "/api/v1/llm/settings",
            headers=h,
            json={
                "llm_retry_count": 2,
                "llm_retry_backoff_seconds": 0.0,
                "llm_fallback_models": ["mock:echo-mini"],
            },
        )
        assert patch.status_code == 200

        res = client.post(
            "/api/v1/assistants/chat",
            headers=h,
            json={"assistant": "general", "message": "Hi after outage"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["model_used"] == "mock:echo-mini"
        assert body["provider"] == "mock"
        assert body["attempts"] == 4  # 3 primary tries + 1 fallback success
        assert body["cost_usd"] == pytest.approx(0.00002)
        assert len(body["attempts_detail"]) == 4
        assert [item["status"] for item in body["attempts_detail"]].count("failed") == 3
        assert sum(item["cost_usd"] for item in body["attempts_detail"]) == pytest.approx(body["cost_usd"])
        assert body["tool_events"] == []

        usage = client.get("/api/v1/llm/usage", headers=h).json()
        assert len(usage) == 4
        assert sum(1 for u in usage if u["status"] == "failed") == 3
        assert sum(1 for u in usage if u["status"] == "succeeded") == 1
        assert secret not in str(usage)

        summary = client.get("/api/v1/llm/usage/summary", headers=h).json()
        assert summary["total_calls"] == 4
        assert summary["failed_calls"] == 3
        assert summary["total_cost_usd"] == pytest.approx(0.00002)

        # Now make fallback fail too -> distinct ExhaustedFallbacksError (503)
        registry.register_mock_model(
            "mock:echo-mini",
            ScriptedChatModel(name_label="fail-fallback", outcomes=[RuntimeError(f"503 server error {secret}")]),
        )
        exhausted = client.post(
            "/api/v1/assistants/chat",
            headers=h,
            json={"assistant": "general", "message": "Everyone down"},
        )
        assert exhausted.status_code == 503
        ex_body = exhausted.json()
        assert ex_body["code"] == "exhausted_fallbacks"
        assert len(ex_body["details"]["attempts"]) == 6
        assert secret not in exhausted.text

        # Log files must never contain the secret
        log_files = list((env["data_dir"] / "logs").glob("*.log"))
        for lf in log_files:
            assert secret not in lf.read_text(encoding="utf-8")
    finally:
        asyncio.run(env["engine"].dispose())


def test_four_assistants_diego_scenario_and_restart_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _build_m5_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    h = env["headers"]
    registry: ModelRegistryService = env["registry"]

    try:
        # 1. General assistant + multi-turn persistence across restart
        c1 = client.post(
            "/api/v1/assistants/chat",
            headers=h,
            json={
                "assistant": "general",
                "message": "Hello, I am Diego.",
                "model_id": "mock:echo-mini",
            },
        )
        assert c1.status_code == 200
        cid = c1.json()["conversation_id"]

        # Simulate server restart on the same SQLite database
        engine2 = create_database_engine(env["db_path"])
        try:
            sessions2 = create_session_factory(engine2)
            repo2 = AssistantRepository(sessions2)
            reg2 = ModelRegistryService(sessions2, env["mgr"])
            gw2 = LLMGateway(sessions2, env["mgr"], reg2)
            orch2 = AssistantOrchestrator(
                gw2,
                repo2,
                CalendarService(repo2),
                TaskService(repo2),
                NoteService(repo2),
            )
            app2 = create_app(
                env["mgr"],
                repo2,
                db_path=env["db_path"],
                model_registry=reg2,
                llm_gateway=gw2,
                orchestrator=orch2,
            )
            client2 = TestClient(app2)

            echo2 = ScriptedChatModel(
                name_label="general-restart",
                outcomes=[AIMessage(content="Welcome back Diego!")],
            )
            reg2.register_mock_model("mock:echo-mini", echo2)
            c2 = client2.post(
                "/api/v1/assistants/chat",
                headers=h,
                json={
                    "assistant": "general",
                    "conversation_id": cid,
                    "message": "Do you still remember me?",
                    "model_id": "mock:echo-mini",
                },
            )
            assert c2.status_code == 200
            # Verify prior messages from before restart were passed into LLM prompt
            sent_contents = [m["content"] for m in echo2.seen_prompts[0]]
            assert any("Hello, I am Diego." in txt for txt in sent_contents)

            conv = client2.get(f"/api/v1/conversations/{cid}", headers=h).json()
            assert len(conv["messages"]) == 4

            # 2. Personalised assistant saves preference facts
            pref_res = client2.post(
                "/api/v1/assistants/chat",
                headers=h,
                json={
                    "assistant": "personalised",
                    "message": "Please remember: never schedule anything on Fridays and keep answers short.",
                    "model_id": "mock:echo-mini",
                },
            )
            assert pref_res.status_code == 200
            facts = client2.get("/api/v1/memory-facts", headers=h).json()
            assert any("Fridays" in f["fact_text"] for f in facts)

            # 3. Calendar assistant creates an event via M3 CalendarService & enforces Friday rule
            def _cal_model(messages: list[BaseMessage]) -> AIMessage:
                if messages[-1].type == "tool":
                    return AIMessage(content=f"Calendar result: {messages[-1].content}")
                user_text = str(messages[-1].content)
                if "Friday" in user_text:
                    return AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "create_calendar_event",
                                "args": {
                                    "title": "Friday Review",
                                    "start_at": "2026-12-18T10:00:00+00:00",
                                    "end_at": "2026-12-18T11:00:00+00:00",
                                },
                                "id": "call_fri",
                            }
                        ],
                    )
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_calendar_event",
                            "args": {
                                "title": "Sprint Planning",
                                "start_at": "2026-12-17T10:00:00+00:00",
                                "end_at": "2026-12-17T11:00:00+00:00",
                            },
                            "id": "call_thu",
                        }
                    ],
                )

            reg2.register_mock_model(
                "mock:echo-mini",
                ScriptedChatModel(name_label="cal", outcomes=[_cal_model, _cal_model, _cal_model, _cal_model]),
            )
            thu_res = client2.post(
                "/api/v1/assistants/chat",
                headers=h,
                json={
                    "assistant": "calendar",
                    "message": "Schedule Sprint Planning on Thursday",
                    "model_id": "mock:echo-mini",
                },
            )
            assert thu_res.status_code == 200
            assert len(client2.get("/api/v1/events", headers=h).json()) == 1

            fri_res = client2.post(
                "/api/v1/assistants/chat",
                headers=h,
                json={
                    "assistant": "calendar",
                    "message": "Schedule Friday Review on Friday",
                    "model_id": "mock:echo-mini",
                },
            )
            assert fri_res.status_code == 200
            assert "Fridays" in fri_res.json()["reply"]
            # Event count stays 1 because Friday booking was blocked!
            assert len(client2.get("/api/v1/events", headers=h).json()) == 1

            # 4. Task assistant asks for clarification on ambiguous match ("the report")
            client2.post("/api/v1/tasks", headers=h, json={"title": "Q4 Budget Report", "priority": 1})
            client2.post("/api/v1/tasks", headers=h, json={"title": "Expense Report", "priority": 2})

            def _task_model(messages: list[BaseMessage]) -> AIMessage:
                if messages[-1].type == "tool":
                    return AIMessage(content=f"Task tool: {messages[-1].content}")
                user_text = str(messages[-1].content)
                query = "Q4 Budget Report" if "Q4 Budget" in user_text else "Report"
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "update_task_by_query",
                            "args": {"query": query, "status": "completed"},
                            "id": "call_task",
                        }
                    ],
                )

            reg2.register_mock_model(
                "mock:echo-mini",
                ScriptedChatModel(name_label="task", outcomes=[_task_model, _task_model, _task_model, _task_model]),
            )
            ambig = client2.post(
                "/api/v1/assistants/chat",
                headers=h,
                json={"assistant": "task", "message": "Mark the Report done", "model_id": "mock:echo-mini"},
            )
            assert ambig.status_code == 200
            assert ambig.json()["needs_clarification"] is True
            assert "Which one did you mean" in ambig.json()["reply"]

            clear = client2.post(
                "/api/v1/assistants/chat",
                headers=h,
                json={
                    "assistant": "task",
                    "conversation_id": ambig.json()["conversation_id"],
                    "message": "I mean Q4 Budget Report",
                    "model_id": "mock:echo-mini",
                },
            )
            assert clear.status_code == 200
            assert clear.json()["needs_clarification"] is False
            tasks_now = client2.get("/api/v1/tasks", headers=h).json()
            q4 = next(t for t in tasks_now if t["title"] == "Q4 Budget Report")
            exp = next(t for t in tasks_now if t["title"] == "Expense Report")
            assert q4["status"] == "completed"
            assert exp["status"] == "open"
        finally:
            asyncio.run(engine2.dispose())
    finally:
        asyncio.run(env["engine"].dispose())


def test_anthropic_provider_wiring_and_no_secret_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from langchain_openai import ChatOpenAI

    env = _build_m5_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    h = env["headers"]
    gateway: LLMGateway = env["gateway"]
    registry: ModelRegistryService = env["registry"]

    try:
        # Without AICP_API_KEY, switching default to Anthropic blocks cleanly
        blocked = client.put(
            "/api/v1/llm/default-model",
            headers=h,
            json={"model_id": "anthropic/claude-haiku-5-5"},
        )
        assert blocked.status_code == 400
        assert blocked.json()["code"] == "model_unavailable"

        # With AICP_API_KEY, default switch works and builds ChatOpenAI without leaks
        ant_secret = "sk-ant-api03-offline-test-secret-99999"
        monkeypatch.setenv("AICP_API_KEY", ant_secret)
        switched = client.put(
            "/api/v1/llm/default-model",
            headers=h,
            json={"model_id": "anthropic/claude-haiku-5-5"},
        )
        assert switched.status_code == 200
        row = asyncio.run(registry.get_model_row("anthropic/claude-haiku-5-5"))
        chat_model = gateway._build_chat_model(row)
        assert isinstance(chat_model, ChatOpenAI)
        assert chat_model.model_name == "anthropic/claude-haiku-5-5"
        assert str(chat_model.openai_api_base).rstrip("/") == "https://aicp.us.deloitte.com/v1"
        assert ant_secret not in client.get("/api/v1/llm/models", headers=h).text
        assert gateway._scrub_secrets(f"Anthropic error with {ant_secret}") == "Anthropic error with [REDACTED]"

        # Verify GET /api/v1/llm/providers + PUT /api/v1/llm/models/{model_id} + explicit model_id check in chat
        providers = client.get("/api/v1/llm/providers", headers=h)
        assert providers.status_code == 200
        ant_p = next(p for p in providers.json() if p["provider"] == "aicp")
        assert ant_p["available"] is True
        assert ant_p["has_api_key"] is True
        assert ant_p["models"][0]["id"] == "anthropic/claude-haiku-5-5"

        # Add a stronger/expensive mock model via POST, then update price via PUT and disable/enable it
        client.post(
            "/api/v1/llm/models",
            headers=h,
            json={
                "id": "mock:expensive",
                "provider": "mock",
                "model_name": "expensive",
                "tier": 4,
                "input_cost_per_1k": 0.01,
                "output_cost_per_1k": 0.04,
                "api_key_env_var": "",
                "is_enabled": True,
            },
        )
        upd = client.put(
            "/api/v1/llm/models/mock:expensive",
            headers=h,
            json={"input_cost_per_1k": 0.02, "is_enabled": True},
        )
        assert upd.status_code == 200
        assert upd.json()["input_cost_per_1k"] == 0.02

        # Using explicit model_id on /assistants/chat returns warnings when stronger/costlier
        warn_chat = client.post(
            "/api/v1/assistants/chat",
            headers=h,
            json={"assistant": "general", "message": "Hello", "model_id": "mock:expensive"},
        )
        assert warn_chat.status_code == 200
        assert any("stronger" in w for w in warn_chat.json()["warnings"])
        assert any("more expensive" in w for w in warn_chat.json()["warnings"])

        # Disabling via PUT blocks explicit model_id usage in /assistants/chat
        client.put("/api/v1/llm/models/mock:expensive", headers=h, json={"is_enabled": False})
        blocked_chat = client.post(
            "/api/v1/assistants/chat",
            headers=h,
            json={"assistant": "general", "message": "Hello", "model_id": "mock:expensive"},
        )
        assert blocked_chat.status_code == 400
        assert blocked_chat.json()["code"] == "model_unavailable"
    finally:
        asyncio.run(env["engine"].dispose())


def test_live_assistant_stream_cursor_resume_and_workspace_administration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _build_m5_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    headers = env["headers"]
    registry: ModelRegistryService = env["registry"]
    registry.register_mock_model(
        "mock:echo-mini",
        StreamingChatModel(name_label="stream", outcomes=[AIMessage(content="unused")]),
    )
    try:
        response = client.post(
            "/api/v1/assistants/chat/stream",
            headers=headers,
            json={"assistant": "general", "message": "Say hello", "model_id": "mock:echo-mini"},
        )
        assert response.status_code == 200
        records = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        payloads = [__import__("json").loads(line) for line in records]
        started = payloads[0]
        stream_id = started["stream_id"]
        tokens = [item["token"] for item in payloads if "token" in item]
        assert tokens == ["A streamed ", "assistant reply."], response.text
        completed = next(item["result"] for item in payloads if "result" in item)
        assert completed["reply"] == "A streamed assistant reply."

        resumed = client.get(
            f"/api/v1/assistants/streams/{stream_id}?after=1", headers=headers
        )
        assert resumed.status_code == 200
        assert "A streamed " in resumed.text
        assert "assistant reply." in resumed.text

        extra_root = tmp_path / "extra-workspace"
        extra_root.mkdir()
        added = client.post("/api/v1/workspaces", headers=headers, json={"path": str(extra_root)})
        assert added.status_code == 200
        assert str(extra_root.resolve()) in added.json()["items"]
        assert str(extra_root.resolve()) in [str(path) for path in env["mgr"].current.allowed_workspaces]
        removed = client.delete(
            "/api/v1/workspaces", headers=headers, params={"path": str(extra_root)}
        )
        assert removed.status_code == 200
        assert str(extra_root.resolve()) not in removed.json()["items"]
    finally:
        asyncio.run(env["engine"].dispose())
