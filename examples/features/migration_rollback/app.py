"""Inputs: The migration adds a nullable note column, and the seeded entry leaves that
column empty.

Output: Rollback keeps the entry and reports the upgrade as pending again.

A generated reversal can refuse to remove a column once it contains data.
"""

from pathlib import Path
import sqlite3

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    cli(root, "seed")
    cli(root, "rollback")
    with sqlite3.connect(root / "narabi.sqlite3") as connection:
        assert connection.execute("SELECT * FROM entry").fetchall() == [(1, "demo entry")]
    assert "Pending: 000002_add_note" in cli(root, "status").stdout
