from pathlib import Path

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    result = cli(root, "doctor")
    assert "Database connection check passed." in result.stdout
    assert "Discovered models: 1" in result.stdout
