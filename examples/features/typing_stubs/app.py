from examples.features._support import cli, initialize, project


with project() as root:
    initialize(root)
    result = cli(root, "stubs", "models")
    assert "class Entry" in result.stdout
    assert "def create" in result.stdout
