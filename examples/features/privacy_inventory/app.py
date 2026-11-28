"""Inputs: The checked-in Entry model marks its name Personal.

Output: The CLI reports models.Entry.name: Personal without creating a database.

Inventory inspects annotations and does not sample stored values.
"""

from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    result = cli(root, "privacy", "inventory")
    assert "models.Entry.name: Personal" in result.stdout
    assert not (root / "narabi.sqlite3").exists()
