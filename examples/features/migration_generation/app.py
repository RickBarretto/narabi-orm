from examples.features._support import initialize, cli, project



with project() as root:
    initialize(root)
    assert 'CREATE TABLE "entry"' in cli(root, "diff").stdout
    cli(root, "migration", "create", "initial")
    source = root / "migrations" / "000001_initial.py"
    assert "@migrate" in source.read_text()
    assert "No schema changes" in cli(root, "diff").stdout
