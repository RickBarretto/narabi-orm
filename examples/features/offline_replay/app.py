from examples.features._support import initialize, cli, project



with project() as root:
    initialize(root)
    cli(root, "migration", "create", "initial")
    schema = cli(root, "schema")
    assert 'CREATE TABLE "entry"' in schema.stdout
    assert not (root / "narabi.sqlite3").exists()
