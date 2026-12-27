from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Sequence

from langchain_openai import ChatOpenAI
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from assistant.config import ConfigurationError, SettingsManager
from assistant.db.models import LLMModelRow, LLMUsageRow, utc_now
from assistant.errors import (
    AssistantError,
    ExhaustedFallbacksError,
    NotFoundError,
)
from assistant.logging_setup import redact_sensitive_data
from assistant.observability import RunTracker

logger = logging.getLogger(__name__)


DEFAULT_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": "anthropic/claude-haiku-5-5",
        "provider": "aicp",
        "model_name": "anthropic/claude-haiku-5-5",
        "tier": 1,
        "input_cost_per_1k": 0.0008,
        "output_cost_per_1k": 0.004,
        "api_key_env_var": "AICP_API_KEY",
        "is_enabled": True,
        "is_default": True,
    },
    {
        "id": "mock:echo-mini",
        "provider": "mock",
        "model_name": "echo-mini",
        "tier": 1,
        "input_cost_per_1k": 0.0001,
        "output_cost_per_1k": 0.0002,
        "api_key_env_var": "",
        "is_enabled": True,
        "is_default": False,
    },
)


class _LocalMockChatModel(BaseChatModel):
    """Deterministic offline BaseChatModel used when provider == 'mock'."""

    model_name: str = "echo-mini"

    @property
    def _llm_type(self) -> str:
        return "local-mock"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        last_user = ""
        system_hint = ""
        for msg in messages:
            content = str(msg.content)
            if msg.type == "human":
                last_user = content
            elif msg.type == "system":
                system_hint = content
        reply = f"[mock:{self.model_name}] {last_user}".strip()
        if "Keep answers short" in system_hint or "short" in system_hint.lower():
            reply = reply[:120]
        in_tok = max(8, sum(len(str(m.content)) for m in messages) // 4)
        out_tok = max(6, len(reply) // 4)
        ai = AIMessage(
            content=reply,
            usage_metadata={
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "total_tokens": in_tok + out_tok,
            },
        )
        return ChatResult(generations=[ChatGeneration(message=ai)])


@dataclass
class GatewayResult:
    message: AIMessage
    model_id: str
    provider: str
    model_name: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    attempts: int
    selected_reason: str


def _classify_error(exc: Exception) -> str:
    msg = str(exc).lower()
    name = type(exc).__name__.lower()
    if isinstance(exc, TimeoutError) or "timeout" in msg or "timed out" in msg or "timeout" in name:
        return "timeout"
    if "429" in msg or "rate_limit" in msg or "rate limit" in msg or "ratelimit" in name:
        return "rate_limit"
    if (
        "401" in msg
        or "403" in msg
        or "unauthorized" in msg
        or "auth" in name
        or "api key" in msg
        or "api_key" in msg
    ):
        return "auth_error"
    if any(code in msg for code in ("500", "502", "503", "504", "server error", "unavailable")):
        return "server_error"
    if isinstance(exc, ValueError) or "invalid output" in msg or "invalid_output" in msg:
        return "invalid_output"
    return "server_error"


class ModelRegistryService:
    """Manages registered LLM models, pricing, availability checks, and default switching."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings_manager: SettingsManager,
    ) -> None:
        self._sessions = session_factory
        self._settings = settings_manager
        self._provider_factories: dict[str, Callable[[LLMModelRow], BaseChatModel]] = {}
        self._custom_models: dict[str, BaseChatModel] = {}

    def register_provider_factory(
        self, provider: str, factory: Callable[[LLMModelRow], BaseChatModel]
    ) -> None:
        self._provider_factories[provider.strip().lower()] = factory

    def register_mock_model(self, model_id: str, chat_model: BaseChatModel) -> None:
        self._custom_models[model_id] = chat_model

    async def seed_defaults(self) -> None:
        async with self._sessions() as sess:
            rows = (await sess.execute(select(LLMModelRow))).scalars().all()
            if rows:
                if not any(r.id == DEFAULT_CATALOG[0]["id"] for r in rows):
                    item = DEFAULT_CATALOG[0]
                    old_default = next((r for r in rows if r.is_default), None)
                    migrate_default = old_default is not None and old_default.id == "anthropic:claude-haiku-5-5"
                    if migrate_default:
                        old_default.is_default = False
                        old_default.is_enabled = False
                    sess.add(LLMModelRow(
                        id=item["id"], provider=item["provider"], model_name=item["model_name"],
                        tier=item["tier"], input_cost_per_1k=item["input_cost_per_1k"],
                        output_cost_per_1k=item["output_cost_per_1k"],
                        api_key_env_var=item["api_key_env_var"], is_enabled=True,
                        is_default=migrate_default,
                    ))
                    await sess.commit()
                return
            default_id = self._settings.current.llm_default_model
            for item in DEFAULT_CATALOG:
                sess.add(
                    LLMModelRow(
                        id=item["id"],
                        provider=item["provider"],
                        model_name=item["model_name"],
                        tier=item["tier"],
                        input_cost_per_1k=item["input_cost_per_1k"],
                        output_cost_per_1k=item["output_cost_per_1k"],
                        api_key_env_var=item["api_key_env_var"],
                        is_enabled=item["is_enabled"],
                        is_default=(item["id"] == default_id),
                    )
                )
            await sess.commit()

    def is_available(self, row: LLMModelRow) -> tuple[bool, str | None]:
        if not row.is_enabled:
            return False, f"Model '{row.id}' is disabled."
        if row.id in self._custom_models or row.provider.lower() in self._provider_factories:
            return True, None
        if row.provider.lower() == "mock":
            return True, None
        env_var = row.api_key_env_var.strip()
        if env_var and os.environ.get(env_var, "").strip():
            return True, None
        return False, f"Missing API key environment variable '{env_var or 'API_KEY'}' for '{row.id}'."

    def _row_to_dict(self, row: LLMModelRow) -> dict[str, Any]:
        available, reason = self.is_available(row)
        return {
            "id": row.id,
            "provider": row.provider,
            "model_name": row.model_name,
            "tier": row.tier,
            "input_cost_per_1k": row.input_cost_per_1k,
            "output_cost_per_1k": row.output_cost_per_1k,
            "api_key_env_var": row.api_key_env_var,
            "is_enabled": row.is_enabled,
            "is_default": row.is_default,
            "available": available,
            "unavailable_reason": reason,
        }

    async def list_models(self) -> list[dict[str, Any]]:
        await self.seed_defaults()
        async with self._sessions() as sess:
            rows = (
                await sess.execute(select(LLMModelRow).order_by(LLMModelRow.tier, LLMModelRow.id))
            ).scalars().all()
            return [self._row_to_dict(r) for r in rows]

    async def get_model_row(self, model_id: str) -> LLMModelRow:
        await self.seed_defaults()
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(LLMModelRow).where(LLMModelRow.id == model_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("llm_model", model_id)
            return row

    async def upsert_model(
        self,
        *,
        model_id: str,
        provider: str,
        model_name: str,
        tier: int = 2,
        input_cost_per_1k: float = 0.0,
        output_cost_per_1k: float = 0.0,
        api_key_env_var: str = "AICP_API_KEY",
        is_enabled: bool = True,
    ) -> dict[str, Any]:
        await self.seed_defaults()
        now = utc_now()
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(LLMModelRow).where(LLMModelRow.id == model_id))
            ).scalar_one_or_none()
            if row is None:
                row = LLMModelRow(
                    id=model_id,
                    provider=provider.strip().lower(),
                    model_name=model_name.strip(),
                    tier=tier,
                    input_cost_per_1k=input_cost_per_1k,
                    output_cost_per_1k=output_cost_per_1k,
                    api_key_env_var=api_key_env_var.strip(),
                    is_enabled=is_enabled,
                    is_default=False,
                    created_at=now,
                    updated_at=now,
                )
                sess.add(row)
            else:
                row.provider = provider.strip().lower()
                row.model_name = model_name.strip()
                row.tier = tier
                row.input_cost_per_1k = input_cost_per_1k
                row.output_cost_per_1k = output_cost_per_1k
                row.api_key_env_var = api_key_env_var.strip()
                row.is_enabled = is_enabled
                row.updated_at = now
            await sess.commit()
            return self._row_to_dict(row)

    async def update_model(
        self,
        model_id: str,
        *,
        provider: str | None = None,
        model_name: str | None = None,
        tier: int | None = None,
        input_cost_per_1k: float | None = None,
        output_cost_per_1k: float | None = None,
        api_key_env_var: str | None = None,
        is_enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Update an existing model's configuration, pricing, or enabled status."""
        await self.seed_defaults()
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(LLMModelRow).where(LLMModelRow.id == model_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("llm_model", model_id)
            if provider is not None:
                row.provider = provider.strip().lower()
            if model_name is not None:
                row.model_name = model_name.strip()
            if tier is not None:
                row.tier = tier
            if input_cost_per_1k is not None:
                row.input_cost_per_1k = input_cost_per_1k
            if output_cost_per_1k is not None:
                row.output_cost_per_1k = output_cost_per_1k
            if api_key_env_var is not None:
                row.api_key_env_var = api_key_env_var.strip()
            if is_enabled is not None:
                row.is_enabled = is_enabled
            row.updated_at = utc_now()
            await sess.commit()
            return self._row_to_dict(row)

    async def list_providers(self) -> list[dict[str, Any]]:
        """List registered providers, availability/API-key status, and their models + pricing."""
        models = await self.list_models()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for m in models:
            grouped.setdefault(m["provider"], []).append(m)

        providers: list[dict[str, Any]] = []
        for provider_name, p_models in grouped.items():
            env_var = next((m["api_key_env_var"] for m in p_models if m["api_key_env_var"]), "")
            has_key = bool(env_var and os.environ.get(env_var, "").strip())
            providers.append(
                {
                    "provider": provider_name,
                    "available": any(m["available"] for m in p_models),
                    "api_key_env_var": env_var or None,
                    "has_api_key": has_key,
                    "models": p_models,
                }
            )
        return providers

    @staticmethod
    def _compare_warnings(current_default: LLMModelRow | None, target: LLMModelRow) -> list[str]:
        warnings: list[str] = []
        if current_default and current_default.id != target.id:
            if target.tier > current_default.tier:
                warnings.append(
                    f"Model '{target.id}' (tier {target.tier}) is notably stronger than "
                    f"'{current_default.id}' (tier {current_default.tier})."
                )
            old_price = current_default.input_cost_per_1k + current_default.output_cost_per_1k
            new_price = target.input_cost_per_1k + target.output_cost_per_1k
            if old_price > 0 and new_price >= 2.0 * old_price:
                ratio = round(new_price / old_price, 1)
                warnings.append(
                    f"Model '{target.id}' is ~{ratio}x more expensive per 1k tokens than "
                    f"'{current_default.id}'."
                )
        return warnings

    async def validate_model_selection(self, model_id: str) -> list[str]:
        """Ensure a requested model is enabled/available and return tier/cost warnings."""
        await self.seed_defaults()
        async with self._sessions() as sess:
            rows = (await sess.execute(select(LLMModelRow))).scalars().all()
            by_id = {r.id: r for r in rows}
            target = by_id.get(model_id)
            if target is None:
                raise NotFoundError("llm_model", model_id)
            available, reason = self.is_available(target)
            if not available:
                raise AssistantError(
                    code="model_unavailable",
                    message=reason or f"Model '{model_id}' is unavailable.",
                    status_code=400,
                    details={"model_id": model_id},
                )
            current_default = next((r for r in rows if r.is_default), None)
            return self._compare_warnings(current_default, target)

    async def set_default_model(self, model_id: str) -> dict[str, Any]:
        """Validate availability and emit strength/cost warnings before changing default model."""
        warnings = await self.validate_model_selection(model_id)
        async with self._sessions() as sess:
            rows = (await sess.execute(select(LLMModelRow))).scalars().all()
            target = next(r for r in rows if r.id == model_id)
            for r in rows:
                r.is_default = r.id == target.id
                if r.id == target.id:
                    r.updated_at = utc_now()
            await sess.commit()

        self._settings.reload({"llm_default_model": model_id})
        return {
            "default_model": self._row_to_dict(target),
            "warnings": warnings,
        }


class LLMGateway:
    """Single gateway through which all LLM calls run with retry, fallback, cost & secret safety."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings_manager: SettingsManager,
        registry: ModelRegistryService,
        *,
        run_tracker: RunTracker | None = None,
    ) -> None:
        self._sessions = session_factory
        self._settings = settings_manager
        self.registry = registry
        self._run_tracker = run_tracker

    def _scrub_secrets(self, text: str) -> str:
        cleaned = redact_sensitive_data(text)
        secret_vars = {"AICP_API_KEY"}
        for name in list(os.environ):
            if name.endswith("_API_KEY") or name.endswith("_SECRET") or name in secret_vars:
                val = os.environ.get(name, "").strip()
                if val and len(val) >= 4:
                    cleaned = cleaned.replace(val, "[REDACTED]")
        cleaned = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "[REDACTED]", cleaned)
        return cleaned

    def _build_chat_model(self, row: LLMModelRow) -> BaseChatModel:
        if row.id in self.registry._custom_models:
            return self.registry._custom_models[row.id]
        provider = row.provider.lower()
        if provider in self.registry._provider_factories:
            return self.registry._provider_factories[provider](row)
        if provider == "mock":
            return _LocalMockChatModel(model_name=row.model_name)
        env_var = row.api_key_env_var.strip()
        api_key = os.environ.get(env_var, "").strip() if env_var else ""
        if not api_key:
            raise ConfigurationError(
                f"Missing API key environment variable '{env_var}' for provider '{row.provider}'."
            )
        if provider == "aicp":
            return ChatOpenAI(
                model=row.model_name,
                api_key=api_key,
                base_url=os.environ.get("AICP_BASE_URL", "https://aicp.us.deloitte.com/v1"),
                max_retries=0,
            )
        raise ConfigurationError(
            f"Provider '{row.provider}' is not configured with a runtime adapter in this environment."
        )

    @staticmethod
    def _extract_tokens(
        response: AIMessage, messages: Sequence[BaseMessage], output_text: str
    ) -> tuple[int, int]:
        meta = getattr(response, "usage_metadata", None) or {}
        in_tok = meta.get("input_tokens")
        out_tok = meta.get("output_tokens")
        if in_tok is None or out_tok is None:
            resp_meta = getattr(response, "response_metadata", None) or {}
            token_usage = resp_meta.get("token_usage") or resp_meta.get("usage") or {}
            in_tok = token_usage.get("prompt_tokens", token_usage.get("input_tokens"))
            out_tok = token_usage.get("completion_tokens", token_usage.get("output_tokens"))
        if in_tok is None:
            in_tok = max(1, sum(len(str(m.content)) for m in messages) // 4)
        if out_tok is None:
            out_tok = max(1, len(output_text) // 4) if output_text else 0
        return int(in_tok), int(out_tok)

    async def _record_usage(
        self,
        *,
        run_id: str | None,
        assistant_name: str,
        conversation_id: str | None,
        row: LLMModelRow,
        attempt_number: int,
        status: str,
        prompt_version: str,
        selected_reason: str,
        input_json: str,
        output_text: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        error_message: str | None = None,
    ) -> None:
        async with self._sessions() as sess:
            sess.add(
                LLMUsageRow(
                    id=str(uuid.uuid4()),
                    run_id=run_id,
                    assistant_name=assistant_name,
                    conversation_id=conversation_id,
                    model_id=row.id,
                    provider=row.provider,
                    model_name=row.model_name,
                    attempt_number=attempt_number,
                    status=status,
                    prompt_version=prompt_version,
                    selected_reason=selected_reason,
                    input_json=input_json,
                    output_text=output_text,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost_usd,
                    error_message=error_message,
                )
            )
            await sess.commit()

    async def invoke(
        self,
        messages: Sequence[BaseMessage],
        *,
        assistant_name: str,
        conversation_id: str | None = None,
        model_id: str | None = None,
        prompt_version: str = "v1",
        reason: str = "default",
        tools: Sequence[Any] | None = None,
        run_id: str | None = None,
        on_token: Callable[[str], Awaitable[None]] | None = None,
    ) -> GatewayResult:
        settings = self._settings.current
        primary_id = model_id or settings.llm_default_model
        candidate_ids = [primary_id] + [m for m in settings.llm_fallback_models if m != primary_id]

        input_payload = json.dumps(
            [{"role": m.type, "content": str(m.content)} for m in messages],
            ensure_ascii=False,
        )
        input_payload = self._scrub_secrets(input_payload)

        retries = settings.llm_retry_count
        backoff = settings.llm_retry_backoff_seconds
        fallback_on = {item.lower() for item in settings.llm_fallback_on}
        errors_tried: list[dict[str, Any]] = []
        total_attempts = 0

        for idx, cid in enumerate(candidate_ids):
            try:
                row = await self.registry.get_model_row(cid)
            except NotFoundError as exc:
                errors_tried.append({"model_id": cid, "attempt": total_attempts + 1, "error": str(exc)})
                continue

            if not row.is_enabled:
                errors_tried.append(
                    {"model_id": cid, "attempt": total_attempts + 1, "error": f"Model '{cid}' is disabled."}
                )
                continue

            selected_reason = reason if idx == 0 else f"fallback_after:{candidate_ids[idx - 1]}"
            for retry_idx in range(retries + 1):
                total_attempts += 1
                try:
                    chat_model = self._build_chat_model(row)
                    runnable: Any = chat_model
                    if tools:
                        try:
                            runnable = chat_model.bind_tools(list(tools))
                        except NotImplementedError:
                            runnable = chat_model

                    if on_token is None:
                        ai_msg: AIMessage = await runnable.ainvoke(list(messages))
                    else:
                        streamed: Any = None
                        async for chunk in runnable.astream(list(messages)):
                            streamed = chunk if streamed is None else streamed + chunk
                            content = getattr(chunk, "content", "")
                            if isinstance(content, str) and content:
                                await on_token(content)
                        if streamed is None:
                            raise ValueError("Invalid output: empty LLM stream.")
                        if isinstance(streamed, AIMessage):
                            ai_msg = streamed
                        else:
                            ai_msg = AIMessage(
                                content=getattr(streamed, "content", ""),
                                additional_kwargs=getattr(streamed, "additional_kwargs", {}),
                                response_metadata=getattr(streamed, "response_metadata", {}),
                                usage_metadata=getattr(streamed, "usage_metadata", None),
                                tool_calls=getattr(streamed, "tool_calls", []),
                                invalid_tool_calls=getattr(streamed, "invalid_tool_calls", []),
                            )
                    if not isinstance(ai_msg, AIMessage):
                        ai_msg = AIMessage(content=str(getattr(ai_msg, "content", ai_msg)))
                    out_text = str(ai_msg.content) if ai_msg.content is not None else ""
                    if not out_text.strip() and not getattr(ai_msg, "tool_calls", None):
                        raise ValueError("Invalid output: empty LLM response.")

                    in_tok, out_tok = self._extract_tokens(ai_msg, messages, out_text)
                    cost_usd = round(
                        (in_tok / 1000.0) * row.input_cost_per_1k
                        + (out_tok / 1000.0) * row.output_cost_per_1k,
                        8,
                    )
                    await self._record_usage(
                        run_id=run_id,
                        assistant_name=assistant_name,
                        conversation_id=conversation_id,
                        row=row,
                        attempt_number=total_attempts,
                        status="succeeded",
                        prompt_version=prompt_version,
                        selected_reason=selected_reason,
                        input_json=input_payload,
                        output_text=self._scrub_secrets(out_text),
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        cost_usd=cost_usd,
                    )
                    if self._run_tracker is not None:
                        with self._run_tracker.track(cost=cost_usd, run_id=run_id) as _:
                            pass

                    return GatewayResult(
                        message=ai_msg,
                        model_id=row.id,
                        provider=row.provider,
                        model_name=row.model_name,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        cost_usd=cost_usd,
                        attempts=total_attempts,
                        selected_reason=selected_reason,
                    )
                except Exception as exc:
                    if on_token is not None:
                        # A failed attempt may already have emitted partial text. Tell stream
                        # clients to discard it before a retry or fallback begins.
                        await on_token("\u0000RESET\u0000")
                    category = _classify_error(exc)
                    safe_err = self._scrub_secrets(str(exc))
                    await self._record_usage(
                        run_id=run_id,
                        assistant_name=assistant_name,
                        conversation_id=conversation_id,
                        row=row,
                        attempt_number=total_attempts,
                        status="failed",
                        prompt_version=prompt_version,
                        selected_reason=selected_reason,
                        input_json=input_payload,
                        output_text="",
                        input_tokens=0,
                        output_tokens=0,
                        cost_usd=0.0,
                        error_message=f"[{category}] {safe_err}",
                    )
                    errors_tried.append(
                        {
                            "model_id": row.id,
                            "attempt": total_attempts,
                            "category": category,
                            "error": safe_err,
                        }
                    )
                    logger.warning(
                        "LLM call failed model=%s attempt=%d category=%s error=%s",
                        row.id,
                        total_attempts,
                        category,
                        safe_err,
                    )
                    if retry_idx < retries and backoff > 0:
                        await asyncio.sleep(backoff * (retry_idx + 1))

            # If error category is outside configured fallback_on triggers, stop cascading.
            if errors_tried and errors_tried[-1].get("category") not in fallback_on:
                break

        raise ExhaustedFallbacksError(errors_tried)

    async def list_usage(self, *, limit: int = 50) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(LLMUsageRow).order_by(LLMUsageRow.created_at.desc()).limit(limit)
                )
            ).scalars().all()
            return [
                {
                    "id": r.id,
                    "run_id": r.run_id,
                    "assistant_name": r.assistant_name,
                    "conversation_id": r.conversation_id,
                    "model_id": r.model_id,
                    "provider": r.provider,
                    "attempt_number": r.attempt_number,
                    "status": r.status,
                    "prompt_version": r.prompt_version,
                    "selected_reason": r.selected_reason,
                    "input_tokens": r.input_tokens,
                    "output_tokens": r.output_tokens,
                    "cost_usd": r.cost_usd,
                    "error_message": r.error_message,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    async def list_usage_for_run(self, run_id: str | None) -> list[dict[str, Any]]:
        if not run_id:
            return []
        async with self._sessions() as sess:
            rows = (await sess.execute(select(LLMUsageRow).where(LLMUsageRow.run_id == run_id).order_by(LLMUsageRow.attempt_number.asc()))).scalars().all()
            return [{"run_id": r.run_id, "model_id": r.model_id, "provider": r.provider,
                     "attempt_number": r.attempt_number, "status": r.status,
                     "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                     "cost_usd": r.cost_usd, "error_message": r.error_message}
                    for r in rows]

    async def usage_summary(self) -> dict[str, Any]:
        async with self._sessions() as sess:
            rows = (await sess.execute(select(LLMUsageRow))).scalars().all()
            total_cost = round(sum(r.cost_usd for r in rows), 8)
            by_model: dict[str, dict[str, Any]] = {}
            by_assistant: dict[str, dict[str, Any]] = {}
            for r in rows:
                m_bucket = by_model.setdefault(
                    r.model_id, {"calls": 0, "failed": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
                )
                m_bucket["calls"] += 1
                if r.status != "succeeded":
                    m_bucket["failed"] += 1
                m_bucket["input_tokens"] += r.input_tokens
                m_bucket["output_tokens"] += r.output_tokens
                m_bucket["cost_usd"] = round(m_bucket["cost_usd"] + r.cost_usd, 8)

                a_bucket = by_assistant.setdefault(
                    r.assistant_name, {"calls": 0, "failed": 0, "cost_usd": 0.0}
                )
                a_bucket["calls"] += 1
                if r.status != "succeeded":
                    a_bucket["failed"] += 1
                a_bucket["cost_usd"] = round(a_bucket["cost_usd"] + r.cost_usd, 8)

            return {
                "total_calls": len(rows),
                "succeeded_calls": sum(1 for r in rows if r.status == "succeeded"),
                "failed_calls": sum(1 for r in rows if r.status != "succeeded"),
                "total_input_tokens": sum(r.input_tokens for r in rows),
                "total_output_tokens": sum(r.output_tokens for r in rows),
                "total_cost_usd": total_cost,
                "by_model": by_model,
                "by_assistant": by_assistant,
            }
