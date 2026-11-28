from examples.features._support import initialize, cli, project



with project() as root:
    initialize(root)
    result = cli(root, "privacy", "inventory")
    assert "models.Entry.name: Personal" in result.stdout
    assert not (root / "narabi.sqlite3").exists()
