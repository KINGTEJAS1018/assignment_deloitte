"""Resumable chunked uploads with safety verification and workspace confinement."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from assistant.config import SettingsManager
from assistant.db.models import UploadSessionRow, utc_now
from assistant.errors import AssistantError, ConflictError, NotFoundError
from assistant.jobs.feed import LiveProgressFeed
from assistant.services.files import WorkspaceBoundary


def _verify_upload_safety(filename: str, data: bytes) -> None:
    """Reject spoofed executables and verify basic content-type consistency."""
    if data.startswith(b"MZ") or data.startswith(b"\x7fELF"):
        raise AssistantError(
            f"Upload '{filename}' rejected: executable binary header detected.",
            code="unsafe_upload",
            status_code=400,
        )

    ext = Path(filename).suffix.lower()
    if ext == ".pdf" and not data.startswith(b"%PDF-"):
        raise AssistantError(
            f"Upload '{filename}' rejected: file content does not match PDF header.",
            code="unsafe_upload",
            status_code=400,
        )

    if ext in {".txt", ".md", ".csv", ".json"}:
        if b"\x00" in data or data.startswith(b"#!"):
            raise AssistantError(
                f"Upload '{filename}' rejected: unexpected binary/script content for '{ext}'.",
                code="unsafe_upload",
                status_code=400,
            )
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AssistantError(
                f"Upload '{filename}' rejected: invalid UTF-8 text content.",
                code="unsafe_upload",
                status_code=400,
            ) from exc


class UploadService:
    """Manages chunked uploads that can pause, resume, cancel, and pass safety checks."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        boundary: WorkspaceBoundary,
        settings_manager: SettingsManager,
        feed: LiveProgressFeed,
    ) -> None:
        self._sessions = session_factory
        self._boundary = boundary
        self._settings = settings_manager
        self._feed = feed

    def _part_path(self, upload_id: str) -> Path:
        staging_dir = self._settings.current.data_dir / "uploads"
        staging_dir.mkdir(parents=True, exist_ok=True)
        return staging_dir / f"{upload_id}.part"

    @staticmethod
    def _to_dict(row: UploadSessionRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "filename": row.filename,
            "declared_content_type": row.declared_content_type,
            "target_rel_path": row.target_rel_path,
            "total_bytes": row.total_bytes,
            "received_bytes": row.received_bytes,
            "status": row.status,
            "checksum_sha256": row.checksum_sha256,
            "error_message": row.error_message,
        }

    async def init_upload(
        self,
        *,
        filename: str,
        total_bytes: int,
        target_rel_path: str,
        declared_content_type: str = "text/plain",
    ) -> dict[str, Any]:
        max_bytes = self._settings.current.max_upload_bytes
        if total_bytes <= 0 or total_bytes > max_bytes:
            raise AssistantError(
                f"Upload size {total_bytes} exceeds limit (1..{max_bytes} bytes).",
                code="payload_too_large",
                status_code=413,
            )
        # Validate target path stays inside allowed workspace BEFORE starting upload
        self._boundary.resolve_safe_path(target_rel_path)

        uid = str(uuid.uuid4())
        row = UploadSessionRow(
            id=uid,
            filename=filename,
            declared_content_type=declared_content_type,
            target_rel_path=target_rel_path,
            total_bytes=total_bytes,
            received_bytes=0,
            status="uploading",
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        self._part_path(uid).write_bytes(b"")
        async with self._sessions() as sess:
            sess.add(row)
            await sess.commit()
            data = self._to_dict(row)
        self._feed.publish("upload", uid, "started", detail={"filename": filename})
        return data

    async def get_upload(self, upload_id: str) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(UploadSessionRow).where(UploadSessionRow.id == upload_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("upload", upload_id)
            return self._to_dict(row)

    async def append_chunk(self, upload_id: str, *, offset: int, chunk: bytes) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(UploadSessionRow).where(UploadSessionRow.id == upload_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("upload", upload_id)
            if row.status != "uploading":
                raise ConflictError(f"Upload '{upload_id}' is '{row.status}', cannot append.")
            if offset != row.received_bytes:
                raise ConflictError(
                    f"Expected resume offset {row.received_bytes}, got {offset}.",
                    details={"expected_offset": row.received_bytes},
                )
            if row.received_bytes + len(chunk) > row.total_bytes:
                raise AssistantError("Chunk exceeds declared total_bytes.", status_code=400)

            with self._part_path(upload_id).open("ab") as fh:
                fh.write(chunk)
            row.received_bytes += len(chunk)
            row.updated_at = utc_now()
            await sess.commit()
            data = self._to_dict(row)

        pct = int((data["received_bytes"] / data["total_bytes"]) * 100)
        self._feed.publish("upload", upload_id, "uploading", detail={"progress_pct": pct})
        return data

    async def finalize_upload(self, upload_id: str) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(UploadSessionRow).where(UploadSessionRow.id == upload_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("upload", upload_id)
            if row.status != "uploading":
                raise ConflictError(f"Upload '{upload_id}' is already '{row.status}'.")
            if row.received_bytes != row.total_bytes:
                raise ConflictError(
                    f"Upload incomplete: received {row.received_bytes} of {row.total_bytes} bytes."
                )

            part = self._part_path(upload_id)
            raw = part.read_bytes()
            try:
                _verify_upload_safety(row.filename, raw)
            except AssistantError as exc:
                row.status = "rejected"
                row.error_message = exc.message
                row.updated_at = utc_now()
                await sess.commit()
                part.unlink(missing_ok=True)
                self._feed.publish("upload", upload_id, "rejected", detail={"reason": exc.message})
                raise

            target = self._boundary.resolve_safe_path(row.target_rel_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            part.unlink(missing_ok=True)

            row.checksum_sha256 = hashlib.sha256(raw).hexdigest()
            row.status = "completed"
            row.updated_at = utc_now()
            await sess.commit()
            data = self._to_dict(row)

        self._feed.publish("upload", upload_id, "completed", detail={"path": data["target_rel_path"]})
        return data

    async def cancel_upload(self, upload_id: str) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(UploadSessionRow).where(UploadSessionRow.id == upload_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("upload", upload_id)
            row.status = "cancelled"
            row.updated_at = utc_now()
            await sess.commit()
            data = self._to_dict(row)
        self._part_path(upload_id).unlink(missing_ok=True)
        self._feed.publish("upload", upload_id, "cancelled")
        return data
