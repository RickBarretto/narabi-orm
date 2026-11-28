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
