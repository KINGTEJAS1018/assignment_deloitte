"""M9 single-entry routing, custom assistants, plugins/tools, and routing feedback."""
from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select

from assistant.db.models import CustomAssistantRow, PluginRow, RoutingFeedbackRow, utc_now
from assistant.errors import ConflictError, NotFoundError

_BUILTIN_ASSISTANTS: dict[str, dict[str, Any]] = {
    "calendar": {
        "description": "Schedules, moves, checks clashes, and lists calendar events.",
        "keywords": ("calendar", "event", "meeting", "schedule", "reschedule", "book", "friday", "monday", "tomorrow", "clash", "slot"),
        "permissions": ["calendar:read", "calendar:write"],
    },
    "task": {
        "description": "Creates, updates, prioritizes, and tracks tasks and to-dos.",
        "keywords": ("task", "todo", "to-do", "remind", "reminder", "deadline", "overdue", "backlog", "checklist", "complete"),
        "permissions": ["tasks:read", "tasks:write"],
    },
    "personalised": {
        "description": "Remembers personal preferences, habits, and user context.",
        "keywords": ("remember", "prefer", "preference", "my name", "my favorite", "favourite", "profile", "about me", "i like"),
        "permissions": ["memory:read", "memory:write", "notes:read"],
    },
    "general": {
        "description": "General questions, summaries, brainstorming, and explanations.",
        "keywords": ("summarize", "summary", "explain", "help", "draft", "write", "what is", "how do", "brainstorm", "note"),
        "permissions": ["notes:read"],
    },
}


class RoutingService:
    """Single-entry router plus CRUD for custom assistants, plugins, and feedback."""

    def __init__(self, sessions: Any) -> None:
        self._sessions = sessions

    @staticmethod
    def _assistant_dict(row: CustomAssistantRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description,
            "system_prompt": row.system_prompt,
            "routing_keywords": json.loads(row.routing_keywords_json),
            "permissions": json.loads(row.permissions_json),
            "model_id": row.model_id,
            "is_active": row.is_active,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @staticmethod
    def _plugin_dict(row: PluginRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description,
            "kind": row.kind,
            "endpoint": row.endpoint,
            "permissions": json.loads(row.permissions_json),
            "config": json.loads(row.config_json),
            "is_enabled": row.is_enabled,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    async def list_custom_assistants(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(select(CustomAssistantRow).order_by(CustomAssistantRow.name))).scalars().all()
            return [self._assistant_dict(row) for row in rows]

    async def create_custom_assistant(
        self,
        *,
        name: str,
        description: str = "",
        system_prompt: str = "",
        routing_keywords: list[str] | None = None,
        permissions: list[str] | None = None,
        model_id: str | None = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if clean_name.lower() in _BUILTIN_ASSISTANTS:
            raise ConflictError(f"Assistant name '{clean_name}' conflicts with a built-in assistant.")
        async with self._sessions() as session:
            exists = (await session.execute(
                select(CustomAssistantRow).where(CustomAssistantRow.name == clean_name)
            )).scalar_one_or_none()
            if exists is not None:
                raise ConflictError(f"Custom assistant '{clean_name}' already exists.")
            row = CustomAssistantRow(
                id=str(uuid.uuid4()),
                name=clean_name,
                description=description,
                system_prompt=system_prompt,
                routing_keywords_json=json.dumps([k.strip().lower() for k in (routing_keywords or []) if k.strip()]),
                permissions_json=json.dumps(sorted(set(permissions or []))),
                model_id=model_id,
                is_active=True,
            )
            session.add(row)
            await session.commit()
            return self._assistant_dict(row)

    async def update_custom_assistant(self, assistant_id: str, **updates: Any) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(CustomAssistantRow, assistant_id)
            if row is None:
                raise NotFoundError("custom_assistant", assistant_id)
            if "description" in updates and updates["description"] is not None:
                row.description = updates["description"]
            if "system_prompt" in updates and updates["system_prompt"] is not None:
                row.system_prompt = updates["system_prompt"]
            if "routing_keywords" in updates and updates["routing_keywords"] is not None:
                row.routing_keywords_json = json.dumps(
                    [k.strip().lower() for k in updates["routing_keywords"] if k.strip()]
                )
            if "permissions" in updates and updates["permissions"] is not None:
                row.permissions_json = json.dumps(sorted(set(updates["permissions"])))
            if "model_id" in updates:
                row.model_id = updates["model_id"]
            if "is_active" in updates and updates["is_active"] is not None:
                row.is_active = updates["is_active"]
            row.updated_at = utc_now()
            await session.commit()
            return self._assistant_dict(row)

    async def delete_custom_assistant(self, assistant_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(CustomAssistantRow, assistant_id)
            if row is None:
                raise NotFoundError("custom_assistant", assistant_id)
            await session.delete(row)
            await session.commit()
            return {"id": assistant_id, "deleted": True}

    async def list_plugins(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(select(PluginRow).order_by(PluginRow.name))).scalars().all()
            return [self._plugin_dict(row) for row in rows]

    async def create_plugin(
        self,
        *,
        name: str,
        description: str = "",
        kind: str = "local_tool",
        endpoint: str = "",
        permissions: list[str] | None = None,
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        async with self._sessions() as session:
            exists = (await session.execute(select(PluginRow).where(PluginRow.name == clean_name))).scalar_one_or_none()
            if exists is not None:
                raise ConflictError(f"Plugin '{clean_name}' already exists.")
            row = PluginRow(
                id=str(uuid.uuid4()),
                name=clean_name,
                description=description,
                kind=kind,
                endpoint=endpoint,
                permissions_json=json.dumps(sorted(set(permissions or []))),
                config_json=json.dumps(config or {}),
                is_enabled=True,
            )
            session.add(row)
            await session.commit()
            return self._plugin_dict(row)

    async def update_plugin(self, plugin_id: str, **updates: Any) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(PluginRow, plugin_id)
            if row is None:
                raise NotFoundError("plugin", plugin_id)
            if "description" in updates and updates["description"] is not None:
                row.description = updates["description"]
            if "kind" in updates and updates["kind"] is not None:
                row.kind = updates["kind"]
            if "endpoint" in updates and updates["endpoint"] is not None:
                row.endpoint = updates["endpoint"]
            if "permissions" in updates and updates["permissions"] is not None:
                row.permissions_json = json.dumps(sorted(set(updates["permissions"])))
            if "config" in updates and updates["config"] is not None:
                row.config_json = json.dumps(updates["config"])
            if "is_enabled" in updates and updates["is_enabled"] is not None:
                row.is_enabled = updates["is_enabled"]
            row.updated_at = utc_now()
            await session.commit()
            return self._plugin_dict(row)

    async def delete_plugin(self, plugin_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(PluginRow, plugin_id)
            if row is None:
                raise NotFoundError("plugin", plugin_id)
            await session.delete(row)
            await session.commit()
            return {"id": plugin_id, "deleted": True}

    async def route(self, message: str) -> dict[str, Any]:
        """Select the best assistant(s) for a single input box message and explain why."""
        text_lower = message.casefold()
        candidates: list[dict[str, Any]] = []

        for name, meta in _BUILTIN_ASSISTANTS.items():
            matched = [kw for kw in meta["keywords"] if kw in text_lower]
            if matched:
                candidates.append({
                    "assistant": name,
                    "kind": "builtin",
                    "score": len(matched),
                    "matched_keywords": matched,
                    "reason": f"Matched keywords: {', '.join(matched)}",
                    "permissions": meta["permissions"],
                })

        custom_rows = await self.list_custom_assistants()
        for item in custom_rows:
            if not item["is_active"]:
                continue
            matched = [kw for kw in item["routing_keywords"] if kw in text_lower]
            if matched:
                candidates.append({
                    "assistant": item["name"],
                    "kind": "custom",
                    "score": len(matched) + 0.5,
                    "matched_keywords": matched,
                    "reason": f"Matched custom keywords: {', '.join(matched)}",
                    "permissions": item["permissions"],
                })

        candidates.sort(key=lambda c: c["score"], reverse=True)
        if not candidates:
            return {
                "message": message,
                "none_fits": True,
                "handled_by": [],
                "reason": "No assistant matched this request clearly. Choose an assistant manually or add routing keywords.",
                "candidates": [],
            }

        top_score = candidates[0]["score"]
        selected = [c for c in candidates if c["score"] >= max(1.0, top_score - 1.0)][:3]
        return {
            "message": message,
            "none_fits": False,
            "handled_by": [c["assistant"] for c in selected],
            "reason": "; ".join(f"{c['assistant']}: {c['reason']}" for c in selected),
            "candidates": selected,
        }

    async def record_feedback(
        self,
        *,
        message: str,
        predicted_assistants: list[str],
        corrected_assistant: str,
        note: str = "",
    ) -> dict[str, Any]:
        async with self._sessions() as session:
            row = RoutingFeedbackRow(
                id=str(uuid.uuid4()),
                message=message,
                predicted_assistants_json=json.dumps(predicted_assistants),
                corrected_assistant=corrected_assistant,
                note=note,
            )
            session.add(row)
            await session.commit()
            return {
                "id": row.id,
                "message": row.message,
                "predicted_assistants": predicted_assistants,
                "corrected_assistant": corrected_assistant,
                "note": note,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }

    async def list_feedback(self, *, limit: int = 50) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(
                select(RoutingFeedbackRow).order_by(RoutingFeedbackRow.created_at.desc()).limit(limit)
            )).scalars().all()
            return [
                {
                    "id": row.id,
                    "message": row.message,
                    "predicted_assistants": json.loads(row.predicted_assistants_json),
                    "corrected_assistant": row.corrected_assistant,
                    "note": row.note,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]
