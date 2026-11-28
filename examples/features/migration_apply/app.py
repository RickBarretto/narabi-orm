from examples.features._support import initialize, cli, project



with project() as root:
    initialize(root)
    cli(root, "migration", "create", "initial")
    assert "create entry" in cli(root, "migrate", "--dry-run").stdout
    assert not (root / "narabi.sqlite3").exists()
    cli(root, "migrate")
    cli(root, "migrate")
    assert cli(root, "history").stdout.count("000001_initial") == 1
