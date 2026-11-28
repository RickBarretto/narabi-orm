"""Opt-in pytest fixtures for isolated Actum databases."""

import pytest

from .database import Database


@pytest.fixture
def actum_db(tmp_path):
    """Return a fresh SQLite database path for each test."""
    return Database("sqlite", tmp_path / "actum.sqlite3")
