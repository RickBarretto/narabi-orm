from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    assert 'ADD COLUMN "note"' in cli(root, "diff").stdout
    cli(root, "migration", "create", "add_note")
    source = root / "migrations" / "000002_add_note.py"
    assert "@migrate" in source.read_text()
    assert "No schema changes" in cli(root, "diff").stdout
