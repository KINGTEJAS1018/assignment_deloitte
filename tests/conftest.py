"""Shared pytest fixtures ensuring tests never touch real user data or network."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture()
def isolated_data_dir(tmp_path: Path) -> Path:
    """Return an isolated temporary data directory for a single test."""
    data_dir = tmp_path / "assistant_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir
