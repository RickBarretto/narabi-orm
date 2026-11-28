"""Inputs: The checked-in Python migration declares an entry table.

Output: The CLI prints CREATE TABLE and leaves the SQLite database file absent.

Replay is useful for inspecting the schema before a database is available.
"""

from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    schema = cli(root, "schema")
    assert 'CREATE TABLE "entry"' in schema.stdout
    assert not (root / "narabi.sqlite3").exists()
