"""M7 draft artifacts. These endpoints create previewable content only."""

from __future__ import annotations

from html import escape
import json
import re
import uuid
from typing import Any

from sqlalchemy import select
from assistant.db.models import DraftArtifactRow, utc_now
from assistant.errors import NotFoundError, AssistantError

from langchain_core.messages import HumanMessage, SystemMessage

from assistant.llm.gateway import LLMGateway


def _extract_json_object(raw: str) -> dict[str, Any]:
    """Parse JSON even when a model wraps it in markdown fences or extra prose."""
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise
        parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object.")
    return parsed


class DraftService:
    def __init__(self, gateway: LLMGateway, sessions: Any) -> None:
        self._gateway = gateway
        self._sessions = sessions

    async def get(self, draft_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(DraftArtifactRow, draft_id)
            if row is None:
                raise NotFoundError("draft", draft_id)
            return json.loads(row.payload)

    async def list(self, limit: int = 50) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(select(DraftArtifactRow).order_by(
                DraftArtifactRow.created_at.desc()).limit(limit))).scalars().all()
            return [{key: value for key, value in json.loads(row.payload).items()
                     if key not in {"content", "html"}} for row in rows]

    async def create(self, kind: str, brief: str, model_id: str | None = None) -> dict[str, Any]:
        label = "email" if kind == "email" else "presentation"
        if kind not in {"email", "presentation"} or not brief.strip():
            raise ValueError("A valid draft type and nonblank brief are required.")
        schema = ('{"subject":"...","body":"..."}' if kind == "email" else
                  '{"title":"...","slides":[{"title":"...","bullets":["..."]}]}')
        response = await self._gateway.invoke(
            [SystemMessage(content=f"Write a {label} draft as raw JSON only (no markdown code fences, no extra prose) matching {schema}. Use plain text field values. Do not invent recipients or send anything."),
             HumanMessage(content=brief)],
            assistant_name=f"{label}_draft", model_id=model_id, reason=f"draft:{label}",
        )
        content = str(response.message.content or "").strip()
        try:
            structured = _extract_json_object(content)
            if kind == "email":
                if not isinstance(structured.get("subject"), str) or not isinstance(structured.get("body"), str):
                    raise ValueError("Invalid email fields")
                title = structured["subject"]
                body = "<h1>" + escape(title) + "</h1><pre style='white-space:pre-wrap'>" + escape(structured["body"]) + "</pre>"
            else:
                title = structured["title"]
                slides = structured["slides"]
                if not isinstance(title, str) or not isinstance(slides, list) or not 1 <= len(slides) <= 50:
                    raise ValueError("Invalid slides")
                sections = []
                for slide in slides:
                    if not isinstance(slide["title"], str) or not isinstance(slide["bullets"], list) or not all(isinstance(b, str) for b in slide["bullets"]):
                        raise ValueError("Invalid slide")
                    sections.append("<section><h2>" + escape(slide["title"]) + "</h2><ul>" +
                                    "".join("<li>" + escape(b) + "</li>" for b in slide["bullets"]) + "</ul></section>")
                body = "<h1>" + escape(title) + "</h1>" + "".join(sections)
        except (ValueError, TypeError, KeyError, AttributeError):
            if response.provider != "mock":
                raise AssistantError("Model returned an invalid draft; retry generation.", code="invalid_draft", status_code=502)
            title = f"{label.title()} draft"
            structured = {"subject": title, "body": content} if kind == "email" else {
                "title": title, "slides": [{"title": "Draft", "bullets": [content]}]}
            body = "<h1>" + escape(title) + "</h1><pre style='white-space:pre-wrap'>" + escape(content) + "</pre>"
        html = ("<!doctype html><html><head><meta charset='utf-8'>"
                "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">"
                "<title>Draft preview</title></head><body>" + body + "</body></html>")
        result = {"id": str(uuid.uuid4()), "created_at": utc_now().isoformat(),
                "kind": label, "structure": structured, "title": title, "content": content, "html": html,
                "model_used": response.model_id, "cost_usd": response.cost_usd,
                "sent": False}
        async with self._sessions() as session:
            session.add(DraftArtifactRow(id=result["id"], payload=json.dumps(result)))
            await session.commit()
        return result
