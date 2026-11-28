"""Inputs: The project points to seed_data:seed, which inserts one demo entry.

Output: The CLI reports successful seeding, and the query confirms that one row was
written.

Project seeders run on every invocation. Make repeatable seeders idempotent if you plan
to rerun them.
"""

from pathlib import Path
import sqlite3

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    cli(root, "seed")
    with sqlite3.connect(root / "narabi.sqlite3") as connection:
        assert connection.execute("SELECT name FROM entry").fetchall() == [("demo entry",)]
