"""User-defined workspace boundary and confined file operations."""

from __future__ import annotations

from pathlib import Path

from assistant.core.errors import AccessDeniedError, RecordNotFoundError


class WorkspaceBoundary:
    """Enforces that every file path resolves inside a user-approved workspace."""

    def __init__(self, allowed_roots: list[Path]) -> None:
        self.allowed_roots: list[Path] = [p.expanduser().resolve() for p in allowed_roots]

    def resolve_safe_path(self, target_path: str | Path) -> Path:
        if not self.allowed_roots:
            raise AccessDeniedError(
                "No allowed workspace folders are configured. File access is denied by default."
            )

        raw = Path(target_path)
        if not raw.is_absolute():
            candidate = (self.allowed_roots[0] / raw).resolve()
        else:
            candidate = raw.expanduser().resolve()

        for root in self.allowed_roots:
            if candidate == root or candidate.is_relative_to(root):
                return candidate

        raise AccessDeniedError(
            f"Path '{target_path}' is outside allowed workspace folders.",
            details={"requested": str(target_path)},
        )


class FileService:
    """Transport-agnostic file CRUD strictly confined to WorkspaceBoundary."""

    def __init__(self, boundary: WorkspaceBoundary) -> None:
        self._boundary = boundary

    def list_files(self, directory: str | Path = ".") -> list[dict[str, object]]:
        safe_dir = self._boundary.resolve_safe_path(directory)
        if not safe_dir.exists() or not safe_dir.is_dir():
            raise RecordNotFoundError("directory", str(directory))

        items: list[dict[str, object]] = []
        for entry in sorted(safe_dir.iterdir(), key=lambda p: p.name.lower()):
            resolved = entry.resolve()
            # Ensure symlinks inside workspace cannot point outside allowed_roots
            if not any(
                resolved == root or resolved.is_relative_to(root)
                for root in self._boundary.allowed_roots
            ):
                continue
            items.append(
                {
                    "name": entry.name,
                    "path": str(resolved),
                    "is_dir": entry.is_dir(),
                    "size_bytes": entry.stat().st_size if entry.is_file() else 0,
                }
            )
        return items

    def read_text(self, path: str | Path) -> dict[str, str]:
        safe_path = self._boundary.resolve_safe_path(path)
        if not safe_path.exists() or not safe_path.is_file():
            raise RecordNotFoundError("file", str(path))
        return {
            "path": str(safe_path),
            "content": safe_path.read_text(encoding="utf-8"),
        }

    def write_text(self, path: str | Path, content: str) -> dict[str, object]:
        safe_path = self._boundary.resolve_safe_path(path)
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        safe_path.write_text(content, encoding="utf-8")
        return {
            "path": str(safe_path),
            "bytes_written": len(content.encode("utf-8")),
        }

    def delete_file(self, path: str | Path) -> dict[str, str]:
        safe_path = self._boundary.resolve_safe_path(path)
        if not safe_path.exists() or not safe_path.is_file():
            raise RecordNotFoundError("file", str(path))
        safe_path.unlink()
        return {"deleted": str(safe_path)}
