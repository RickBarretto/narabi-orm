from examples.features._support import initialize, cli, project
from concurrent.futures import ThreadPoolExecutor


with project() as root:
    initialize(root)
    cli(root, "migration", "create", "initial")
    with ThreadPoolExecutor(max_workers=2) as workers:
        attempts = [workers.submit(cli, root, "migrate") for _ in range(2)]
        for attempt in attempts:
            attempt.result()
    assert cli(root, "history").stdout.count("000001_initial") == 1

    (root / "migrations" / "000002_drop.py").write_text(
        'from record import migrate\n\n@migrate\n'
        'async def drop_entry(query):\n    query.drop("entry")\n'
    )
    assert "destructive" in cli(root, "migrate", "--dry-run").stdout
    refused = cli(root, "migrate", check=False)
    assert refused.returncode != 0 and "destructive" in refused.stderr
    cli(root, "migrate", "--allow-destructive")
    assert "000002_drop" in cli(root, "history").stdout
