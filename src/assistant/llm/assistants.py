"""Milestone 5: First 4 LangGraph assistants wired through the single LLMGateway and M2/M3 services."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Awaitable, Callable, TypedDict

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from assistant.db.repositories import AssistantRepository
from assistant.errors import AssistantError
from assistant.llm.gateway import LLMGateway
from assistant.services.calendar import CalendarService
from assistant.services.records import NoteService, TaskService
from assistant.services.memory import MemoryControlService

VALID_ASSISTANTS = ("general", "personalised", "calendar", "task")


class _GraphState(TypedDict):
    assistant_name: str
    user_message: str
    conversation_id: str | None
    model_id: str | None
    run_id: str | None
    prompt_version: str
    reason: str
    messages: list[BaseMessage]
    memory_facts: list[dict[str, Any]]
    reply: str
    model_used: str
    provider: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    attempts: int
    needs_clarification: bool
    tool_events: list[dict[str, Any]]
    attempts_detail: list[dict[str, Any]]
    iterations: int


def _extract_preference_facts(text: str) -> list[tuple[str, str]]:
    """Capture explicit user preferences from natural prompts so personalised memory works reliably."""
    lower = text.strip().lower()
    extracted: list[tuple[str, str]] = []
    if any(
        kw in lower
        for kw in (
            "remember",
            "prefer",
            "never schedule",
            "always keep",
            "my preference",
            "keep answers short",
            "call me",
            "my timezone",
        )
    ):
        clean = re.sub(r"^(please\s+)?remember\s*(that|:)?\s*", "", text.strip(), flags=re.IGNORECASE)
        if clean:
            subject = "calendar_rule" if "friday" in lower or "schedule" in lower else "user_preference"
            extracted.append((subject, clean))
    return extracted


class AssistantOrchestrator:
    """Runs `general`, `personalised`, `calendar`, and `task` assistants on LangGraph + LLMGateway."""

    def __init__(
        self,
        gateway: LLMGateway,
        repo: AssistantRepository,
        calendar_service: CalendarService,
        task_service: TaskService,
        note_service: NoteService,
        memory_service: MemoryControlService | None = None,
    ) -> None:
        self._gateway = gateway
        self._repo = repo
        self._calendar = calendar_service
        self._tasks = task_service
        self._notes = note_service
        self._memory = memory_service or MemoryControlService(repo._sessions)

    def _build_tools(
        self, assistant_name: str, memory_facts: list[dict[str, Any]]
    ) -> list[Any]:
        facts_text = " ".join(f["fact_text"].lower() for f in memory_facts)
        no_fridays = "never" in facts_text and "friday" in facts_text

        if assistant_name == "calendar":

            @tool
            async def list_calendar_events(
                range_start: str | None = None, range_end: str | None = None
            ) -> str:
                """List calendar events, optionally bounded by ISO-8601 range_start and range_end."""
                rs = datetime.fromisoformat(range_start) if range_start else None
                re_ = datetime.fromisoformat(range_end) if range_end else None
                events = await self._calendar.list_occurrences(range_start=rs, range_end=re_)
                return json.dumps(events, ensure_ascii=False)

            @tool
            async def create_calendar_event(
                title: str,
                start_at: str,
                end_at: str,
                timezone_name: str = "UTC",
                description: str = "",
            ) -> str:
                """Create a new calendar event via M3 CalendarService, enforcing user memory rules."""
                start_dt = datetime.fromisoformat(start_at)
                end_dt = datetime.fromisoformat(end_at)
                if no_fridays and start_dt.weekday() == 4:
                    return json.dumps(
                        {
                            "blocked": True,
                            "reason": "Memory rule violated: user prefers never scheduling events on Fridays.",
                        }
                    )
                created, clashes = await self._calendar.create(
                    title=title,
                    description=description,
                    timezone_name=timezone_name,
                    start_at=start_dt,
                    end_at=end_dt,
                )
                return json.dumps({"created": created, "clashes": clashes}, ensure_ascii=False)

            @tool
            async def find_or_reschedule_event(
                query: str,
                new_start_at: str | None = None,
                new_end_at: str | None = None,
            ) -> str:
                """Find an event by title query and optionally reschedule it; asks for clarification on ambiguity."""
                hits = [
                    ev
                    for ev in await self._repo.list_events()
                    if query.lower() in ev["title"].lower()
                    or query.lower() in ev.get("description", "").lower()
                ]
                if not hits:
                    return json.dumps({"found": 0, "message": f"No calendar event matched '{query}'."})
                if len(hits) > 1:
                    return json.dumps(
                        {
                            "needs_clarification": True,
                            "matches": [
                                {"id": e["id"], "title": e["title"], "start_at": e["start_at"]}
                                for e in hits
                            ],
                            "question": f"Multiple events matched '{query}': "
                            + ", ".join(f"{e['title']} ({e['start_at']})" for e in hits)
                            + ". Which one should I update?",
                        },
                        ensure_ascii=False,
                    )
                target = hits[0]
                if new_start_at and new_end_at:
                    ns = datetime.fromisoformat(new_start_at)
                    ne = datetime.fromisoformat(new_end_at)
                    if no_fridays and ns.weekday() == 4:
                        return json.dumps(
                            {
                                "blocked": True,
                                "reason": "Memory rule violated: never schedule events on Fridays.",
                            }
                        )
                    res, clashes = await self._calendar.update(
                        target["id"],
                        expected_version=target["version"],
                        start_at=ns,
                        end_at=ne,
                    )
                    return json.dumps({"updated": res.record, "clashes": clashes}, ensure_ascii=False)
                return json.dumps({"event": target}, ensure_ascii=False)

            return [list_calendar_events, create_calendar_event, find_or_reschedule_event]

        if assistant_name == "task":

            @tool
            async def create_task_item(
                title: str, description: str = "", priority: int = 3
            ) -> str:
                """Create a task in M3 TaskService."""
                task = await self._tasks.create(
                    title=title, description=description, priority=priority, changed_by="assistant:task"
                )
                return json.dumps(task, ensure_ascii=False)

            @tool
            async def list_task_items(status: str | None = None) -> str:
                """List tasks from M3 TaskService."""
                items = await self._tasks.list(status=status)
                if isinstance(items, dict):
                    items = items["items"]
                return json.dumps(items, ensure_ascii=False)

            @tool
            async def update_task_by_query(query: str, status: str = "completed") -> str:
                """Update a task matching query; asks for clarification if multiple tasks/notes match."""
                tasks = [
                    t
                    for t in (lambda page: page["items"] if isinstance(page, dict) else page)(await self._tasks.list())
                    if query.lower() in t["title"].lower()
                    or query.lower() in t.get("description", "").lower()
                ]
                notes = [
                    n
                    for n in (lambda page: page["items"] if isinstance(page, dict) else page)(await self._notes.list())
                    if query.lower() in n["title"].lower()
                    or query.lower() in n.get("content", "").lower()
                ]
                total = len(tasks) + len(notes)
                if total == 0:
                    return json.dumps({"found": 0, "message": f"No task or note matched '{query}'."})
                if len(tasks) > 1 or (tasks and notes):
                    options = [f"Task: {t['title']} ({t['id']})" for t in tasks] + [
                        f"Note: {n['title']} ({n['id']})" for n in notes
                    ]
                    return json.dumps(
                        {
                            "needs_clarification": True,
                            "options": options,
                            "question": f"I found multiple items matching '{query}': "
                            + "; ".join(options)
                            + ". Which one did you mean?",
                        },
                        ensure_ascii=False,
                    )
                if not tasks:
                    return json.dumps(
                        {
                            "needs_clarification": True,
                            "options": [f"Note: {n['title']}" for n in notes],
                            "question": f"'{query}' matched a note rather than a task ({notes[0]['title']}). Did you want to update that note instead?",
                        }
                    )
                target = tasks[0]
                res = await self._tasks.update(
                    target["id"],
                    expected_version=target["version"],
                    status=status,
                    changed_by="assistant:task",
                )
                return json.dumps({"updated": res.record}, ensure_ascii=False)

            @tool
            async def create_note_item(title: str, content: str = "") -> str:
                """Create a note in M3 NoteService."""
                note = await self._notes.create(
                    title=title, content=content, changed_by="assistant:task"
                )
                return json.dumps(note, ensure_ascii=False)

            return [create_task_item, list_task_items, update_task_by_query, create_note_item]

        return []

    @staticmethod
    def _build_system_prompt(
        assistant_name: str, memory_facts: list[dict[str, Any]]
    ) -> str:
        base_prompts = {
            "general": (
                "You are the General Assistant. Answer questions clearly using conversation history "
                "and be concise."
            ),
            "personalised": (
                "You are the Personalised Assistant. Respect and apply all saved user preferences "
                "and style rules below in every response."
            ),
            "calendar": (
                "You are the Calendar Assistant. Use the calendar tools to inspect, create, or update "
                "events. Always check user memory rules (such as blocked days) and ask a clarifying "
                "question if multiple events match."
            ),
            "task": (
                "You are the Task & Notes Assistant. Use task and note tools to inspect, create, and "
                "update items. Never guess when multiple items match; ask a clarifying question instead."
            ),
        }
        prompt = base_prompts[assistant_name]
        if memory_facts:
            rules = "\n".join(f"- [{f['subject']}] {f['fact_text']}" for f in memory_facts)
            prompt += f"\n\nSaved User Preferences & Memory Facts:\n{rules}"
        return prompt

    async def chat(
        self,
        *,
        assistant_name: str,
        message: str,
        conversation_id: str | None = None,
        model_id: str | None = None,
        run_id: str | None = None,
        on_token: Callable[[str], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        name = assistant_name.strip().lower()
        if name not in VALID_ASSISTANTS:
            raise AssistantError(
                code="unknown_assistant",
                message=f"Unknown assistant '{assistant_name}'. Valid options: {', '.join(VALID_ASSISTANTS)}.",
                status_code=400,
            )

        warnings: list[str] = []
        if model_id is not None:
            warnings = await self._gateway.registry.validate_model_selection(model_id)

        tools_for_runtime: list[Any] = []

        async def prepare_context(state: _GraphState) -> dict[str, Any]:
            nonlocal tools_for_runtime
            cid = state["conversation_id"]
            if cid:
                conv = await self._repo.get_conversation(cid)
                await self._repo.add_message(cid, role="user", content=state["user_message"])
                prior = conv["messages"]
            else:
                conv = await self._repo.create_conversation(
                    title=f"{name}:{state['user_message'][:40]}",
                    messages=[{"role": "user", "content": state["user_message"]}],
                )
                cid = conv["id"]
                prior = []

            if name == "personalised":
                for subj, fact in _extract_preference_facts(state["user_message"]):
                    await self._memory.remember(
                        subject=subj, fact_text=fact, source="assistant:personalised"
                    )

            facts = await self._repo.list_memory_facts()
            tools_for_runtime = self._build_tools(name, facts)
            sys_prompt = self._build_system_prompt(name, facts)

            lc_msgs: list[BaseMessage] = [SystemMessage(content=sys_prompt)]
            for m in prior:
                if m["role"] == "user":
                    lc_msgs.append(HumanMessage(content=m["content"]))
                elif m["role"] == "assistant":
                    lc_msgs.append(AIMessage(content=m["content"]))
            lc_msgs.append(HumanMessage(content=state["user_message"]))

            return {
                "conversation_id": cid,
                "memory_facts": facts,
                "messages": lc_msgs,
            }

        async def call_model(state: _GraphState) -> dict[str, Any]:
            res = await self._gateway.invoke(
                state["messages"],
                assistant_name=state["assistant_name"],
                conversation_id=state["conversation_id"],
                model_id=state["model_id"],
                prompt_version=state["prompt_version"],
                reason=state["reason"],
                tools=tools_for_runtime or None,
                run_id=state["run_id"],
                on_token=on_token,
            )
            return {
                "messages": state["messages"] + [res.message],
                "reply": str(res.message.content or ""),
                "model_used": res.model_id,
                "provider": res.provider,
                "input_tokens": state["input_tokens"] + res.input_tokens,
                "output_tokens": state["output_tokens"] + res.output_tokens,
                "cost_usd": round(state["cost_usd"] + res.cost_usd, 8),
                "attempts": state["attempts"] + res.attempts,
                "attempts_detail": await self._gateway.list_usage_for_run(state["run_id"]),
                "iterations": state["iterations"] + 1,
            }

        async def run_tools(state: _GraphState) -> dict[str, Any]:
            last_msg = state["messages"][-1]
            tool_map = {t.name: t for t in tools_for_runtime}
            new_messages = list(state["messages"])
            events = list(state["tool_events"])
            needs_clarification = state["needs_clarification"]

            for tc in getattr(last_msg, "tool_calls", []):
                tname = tc.get("name", "")
                targs = tc.get("args") or {}
                tcall_id = tc.get("id") or tname
                fn = tool_map.get(tname)
                if fn is None:
                    result_str = json.dumps({"error": f"Unknown tool '{tname}'"})
                else:
                    result_str = await fn.ainvoke(targs)
                try:
                    parsed = json.loads(result_str)
                    if isinstance(parsed, dict) and parsed.get("needs_clarification"):
                        needs_clarification = True
                except Exception:
                    pass
                events.append({"tool": tname, "args": targs, "result": result_str})
                new_messages.append(ToolMessage(content=result_str, tool_call_id=tcall_id))

            return {
                "messages": new_messages,
                "tool_events": events,
                "needs_clarification": needs_clarification,
            }

        def route_after_model(state: _GraphState) -> str:
            last = state["messages"][-1]
            if (
                isinstance(last, AIMessage)
                and getattr(last, "tool_calls", None)
                and state["iterations"] < 4
            ):
                return "run_tools"
            return "persist"

        async def persist_turn(state: _GraphState) -> dict[str, Any]:
            reply_text = state["reply"].strip()
            if not reply_text and state["tool_events"]:
                reply_text = str(state["tool_events"][-1]["result"])
            if state["conversation_id"]:
                await self._repo.add_message(
                    state["conversation_id"], role="assistant", content=reply_text
                )
            return {"reply": reply_text}

        graph = StateGraph(_GraphState)
        graph.add_node("prepare", prepare_context)
        graph.add_node("model", call_model)
        graph.add_node("run_tools", run_tools)
        graph.add_node("persist", persist_turn)
        graph.add_edge(START, "prepare")
        graph.add_edge("prepare", "model")
        graph.add_conditional_edges(
            "model",
            route_after_model,
            {"run_tools": "run_tools", "persist": "persist"},
        )
        graph.add_edge("run_tools", "model")
        graph.add_edge("persist", END)

        compiled = graph.compile()
        final_state = await compiled.ainvoke(
            {
                "assistant_name": name,
                "user_message": message,
                "conversation_id": conversation_id,
                "model_id": model_id,
                "run_id": run_id,
                "prompt_version": "v1",
                "reason": f"assistant:{name}",
                "messages": [],
                "memory_facts": [],
                "reply": "",
                "model_used": "",
                "provider": "",
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "attempts": 0,
                "attempts_detail": [],
                "needs_clarification": False,
                "tool_events": [],
                "iterations": 0,
            }
        )

        return {
            "assistant": name,
            "conversation_id": final_state["conversation_id"],
            "reply": final_state["reply"],
            "model_used": final_state["model_used"],
            "provider": final_state["provider"],
            "input_tokens": final_state["input_tokens"],
            "output_tokens": final_state["output_tokens"],
            "cost_usd": final_state["cost_usd"],
            "attempts": final_state["attempts"],
            "attempts_detail": final_state["attempts_detail"],
            "needs_clarification": final_state["needs_clarification"],
            "tool_events": final_state["tool_events"],
            "warnings": warnings,
        }
