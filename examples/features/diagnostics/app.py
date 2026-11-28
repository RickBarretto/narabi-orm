from examples.features._support import apply_initial, cli, project



with project() as root:
    apply_initial(root)
    result = cli(root, "doctor")
    assert "Database connection check passed." in result.stdout
    assert "Discovered models: 1" in result.stdout
