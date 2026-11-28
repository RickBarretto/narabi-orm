from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    schema = cli(root, "schema")
    assert 'CREATE TABLE "entry"' in schema.stdout
    assert not (root / "narabi.sqlite3").exists()
