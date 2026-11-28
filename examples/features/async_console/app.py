from examples.features._support import apply_initial, cli, project



with project() as root:
    apply_initial(root)
    cli(root, "seed")
    result = cli(root, "console", input="await Entry.count\n")
    assert ">>> 1" in result.stdout
