"""Inputs: A checked-in model and migration set up a disposable SQLite project.

Output: Doctor prints the backend, connection status, and the number of discovered
models.

Use doctor to check the connection and status to compare the live schema with migration
history.
"""

from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    result = cli(root, "doctor")
    assert "Database connection check passed." in result.stdout
    assert "Discovered models: 1" in result.stdout
