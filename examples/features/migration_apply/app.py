from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    assert "create entry" in cli(root, "migrate", "--dry-run").stdout
    assert not (root / "narabi.sqlite3").exists()
    cli(root, "migrate")
    cli(root, "migrate")
    assert cli(root, "history").stdout.count("000001_initial") == 1
