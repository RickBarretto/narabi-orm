from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    cli(root, "seed")
    result = cli(root, "console", input="await Entry.count\n")
    assert ">>> 1" in result.stdout
