"""Inputs: The project seed inserts one Entry. The script types 'await Entry.count' into
the console.

Output: The console prints 1 after the prompt.

An interactive session also exposes the configured database as db.
"""

from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    cli(root, "seed")
    result = cli(root, "console", input='print("entry-count", await Entry.count)\n')
    assert "entry-count 1" in result.stdout
