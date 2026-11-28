"""Inputs: The demo applies the initial migration and then adds a column with raw SQL.

Output: Status reports the unexpected column and returns a nonzero exit code.

An unexpected live-schema difference is a reason to investigate before applying more
migrations.
"""

from pathlib import Path
import sqlite3

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    with sqlite3.connect(root / "narabi.sqlite3") as connection:
        connection.execute("ALTER TABLE entry ADD COLUMN unexpected TEXT")
    result = cli(root, "status", check=False)
    assert result.returncode != 0
    assert "Drift: add_column on entry" in result.stdout
