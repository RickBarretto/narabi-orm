"""Opt-in pytest fixtures for isolated Narabi databases."""

from pathlib import Path

import pytest

from .database import Database


@pytest.fixture
def narabi_db(tmp_path: Path) -> Database:
    """Return a fresh SQLite database path for each test."""
    return Database("sqlite", tmp_path / "narabi.sqlite3")
