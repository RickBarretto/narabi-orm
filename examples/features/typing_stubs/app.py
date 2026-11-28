"""Inputs: The CLI imports the checked-in models module.

Output: It prints a declaration for Entry and its generated create method.

Only generate stubs from trusted modules because the generator imports them.
"""

from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    result = cli(root, "stubs", "models")
    assert "class Entry" in result.stdout
    assert "def create" in result.stdout
