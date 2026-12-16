"""Minimal Milestone 6 Knowledge & RAG service: boundary-safe incremental indexing,
hybrid keyword + local vector search, contradiction detection, and cited answers."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from assistant.db.models import KnowledgeChunkRow, utc_now
from assistant.errors import AccessDeniedError, NotFoundError
from assistant.jobs.feed import LiveProgressFeed
from assistant.llm.gateway import LLMGateway
from assistant.services.files import WorkspaceBoundary

SUPPORTED_EXTENSIONS = {".txt", ".md", ".csv", ".json"}
_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "in", "on", "at", "to", "for",
    "of", "and", "or", "with", "what", "when", "where", "who", "how", "why",
    "this", "that", "it", "from", "by", "be", "as", "do", "does", "did",
}


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS]


def _hashed_vector(text: str, dim: int = 128) -> list[float]:
    """Deterministic local 128-dim L2-normalized vector using word tokens + 3-char grams."""
    vec = [0.0] * dim
    tokens = _tokenize(text)
    features = list(tokens)
    for tok in tokens:
        if len(tok) >= 3:
            features.extend(tok[i : i + 3] for i in range(len(tok) - 2))
    if not features:
        return vec
    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _chunk_text(text: str, chunk_size: int = 500, overlap: int = 80) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        chunks.append(clean[start:end].strip())
        if end >= len(clean):
            break
        start = max(start + 1, end - overlap)
    return [c for c in chunks if c]


def _extract_numbers(text: str) -> set[str]:
    """Extract normalized numbers (e.g., 45,000 -> 45000) for contradiction hints."""
    return {m.replace(",", "") for m in re.findall(r"\b\d[\d,]*(?:\.\d+)?\b", text)}


class KnowledgeService:
    """Boundary-safe incremental document indexer and cited hybrid RAG Q&A."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        boundary: WorkspaceBoundary,
        gateway: LLMGateway,
        feed: LiveProgressFeed | None = None,
    ) -> None:
        self._sessions = session_factory
        self._boundary = boundary
        self._gateway = gateway
        self._feed = feed

    async def index_folder(self, folder: str = ".") -> dict[str, Any]:
        """Incrementally index supported files inside an allowed workspace folder."""
        safe_root = self._boundary.resolve_safe_path(folder)
        if not safe_root.exists() or not safe_root.is_dir():
            raise NotFoundError("directory", folder)

        files = sorted(
            p
            for p in safe_root.rglob("*")
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        )

        file_hashes: dict[str, tuple[str, str]] = {}
        for fp in files:
            resolved = self._boundary.resolve_safe_path(fp)
            text = resolved.read_text(encoding="utf-8", errors="replace")
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            file_hashes[str(resolved)] = (digest, text)

        indexed_files = 0
        skipped_files = 0
        removed_files = 0
        total_chunks = 0

        async with self._sessions() as sess:
            rows = (await sess.execute(select(KnowledgeChunkRow))).scalars().all()
            existing_by_path: dict[str, str] = {}
            for r in rows:
                p = Path(r.file_path)
                if p == safe_root or p.is_relative_to(safe_root):
                    existing_by_path[r.file_path] = r.file_hash

            # Delete chunks for files removed from disk inside this folder
            for old_path in set(existing_by_path) - set(file_hashes):
                await sess.execute(
                    delete(KnowledgeChunkRow).where(KnowledgeChunkRow.file_path == old_path)
                )
                removed_files += 1

            # Index new or modified files only
            now = utc_now()
            for path_str, (digest, text) in file_hashes.items():
                if existing_by_path.get(path_str) == digest:
                    skipped_files += 1
                    continue
                if path_str in existing_by_path:
                    await sess.execute(
                        delete(KnowledgeChunkRow).where(KnowledgeChunkRow.file_path == path_str)
                    )
                chunks = _chunk_text(text)
                for idx, chunk in enumerate(chunks):
                    sess.add(
                        KnowledgeChunkRow(
                            id=str(uuid.uuid4()),
                            file_path=path_str,
                            file_hash=digest,
                            chunk_index=idx,
                            content=chunk,
                            vector_json=json.dumps(_hashed_vector(chunk)),
                            updated_at=now,
                        )
                    )
                indexed_files += 1
                total_chunks += len(chunks)

            await sess.commit()

        result = {
            "folder": str(safe_root),
            "indexed_files": indexed_files,
            "skipped_unchanged": skipped_files,
            "removed_files": removed_files,
            "chunks_written": total_chunks,
        }
        if self._feed is not None:
            self._feed.publish("rag", str(safe_root), "indexed", detail=result)
        return result

    async def search(self, query: str, *, top_k: int = 4) -> list[dict[str, Any]]:
        """Hybrid keyword + local vector similarity search confined to WorkspaceBoundary."""
        q_tokens = set(_tokenize(query))
        q_vec = _hashed_vector(query)

        async with self._sessions() as sess:
            rows = (await sess.execute(select(KnowledgeChunkRow))).scalars().all()

        scored: list[dict[str, Any]] = []
        for r in rows:
            try:
                self._boundary.resolve_safe_path(r.file_path)
            except AccessDeniedError:
                continue

            c_tokens = set(_tokenize(r.content))
            kw_score = (len(q_tokens & c_tokens) / len(q_tokens)) if q_tokens else 0.0
            sem_score = max(0.0, _cosine(q_vec, json.loads(r.vector_json)))
            combined = round(0.5 * kw_score + 0.5 * sem_score, 4)

            scored.append(
                {
                    "path": r.file_path,
                    "chunk_index": r.chunk_index,
                    "snippet": r.content[:180],
                    "content": r.content,
                    "keyword_score": round(kw_score, 4),
                    "semantic_score": round(sem_score, 4),
                    "score": combined,
                }
            )

        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:top_k]

    @staticmethod
    def detect_contradictions(chunks: list[dict[str, Any]]) -> list[dict[str, str]]:
        """Detect simple numeric/status contradictions across distinct source files."""
        contradictions: list[dict[str, str]] = []
        for i in range(len(chunks)):
            for j in range(i + 1, len(chunks)):
                a, b = chunks[i], chunks[j]
                if a["path"] == b["path"]:
                    continue
                overlap = set(_tokenize(a["content"])) & set(_tokenize(b["content"]))
                if len(overlap) < 2:
                    continue
                nums_a = _extract_numbers(a["content"])
                nums_b = _extract_numbers(b["content"])
                if nums_a and nums_b and nums_a != nums_b:
                    contradictions.append(
                        {
                            "file_a": Path(a["path"]).name,
                            "file_b": Path(b["path"]).name,
                            "reason": (
                                f"Conflicting numeric values on shared topic ({', '.join(sorted(overlap)[:4])}): "
                                f"{sorted(nums_a)} vs {sorted(nums_b)}."
                            ),
                        }
                    )
        return contradictions

    async def ask(
        self, question: str, *, top_k: int = 4, model_id: str | None = None
    ) -> dict[str, Any]:
        """Answer a question strictly from indexed documents with citations & contradiction warnings."""
        hits = [
            h
            for h in await self.search(question, top_k=top_k)
            if h["score"] >= 0.18 and (h["keyword_score"] > 0 or h["semantic_score"] >= 0.25)
        ]
        if not hits:
            return {
                "found": False,
                "answer": "I couldn't find an answer to that in the indexed documents.",
                "sources": [],
                "contradictions": [],
                "model_used": None,
            }

        contradictions = self.detect_contradictions(hits)
        context_lines = [
            f"[{idx + 1}] ({Path(h['path']).name} #chunk-{h['chunk_index']}, score={h['score']}): {h['content']}"
            for idx, h in enumerate(hits)
        ]
        conflict_note = ""
        if contradictions:
            conflict_note = "\nDetected contradictions between documents:\n" + "\n".join(
                f"- {c['file_a']} vs {c['file_b']}: {c['reason']}" for c in contradictions
            )

        messages = [
            SystemMessage(
                content=(
                    "Answer the question strictly using ONLY the numbered document excerpts below. "
                    "Cite sources inline as [1], [2], etc. If contradictions are noted, mention both views clearly."
                )
            ),
            HumanMessage(
                content=f"Question: {question}\n\nDocuments:\n" + "\n".join(context_lines) + conflict_note
            ),
        ]
        res = await self._gateway.invoke(
            messages,
            assistant_name="rag",
            model_id=model_id,
            reason="rag:ask",
        )
        return {
            "found": True,
            "answer": str(res.message.content or "").strip(),
            "sources": [
                {
                    "ref": idx + 1,
                    "path": h["path"],
                    "chunk_index": h["chunk_index"],
                    "snippet": h["snippet"],
                    "keyword_score": h["keyword_score"],
                    "semantic_score": h["semantic_score"],
                    "score": h["score"],
                }
                for idx, h in enumerate(hits)
            ],
            "contradictions": contradictions,
            "model_used": res.model_id,
        }
