from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import copyfile

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    with ThreadPoolExecutor(max_workers=2) as workers:
        attempts = [workers.submit(cli, root, "migrate") for _ in range(2)]
        for attempt in attempts:
            attempt.result()
    assert cli(root, "history").stdout.count("000001_initial") == 1

    copyfile(root / "review" / "000002_drop.py", root / "migrations" / "000002_drop.py")
    assert "destructive" in cli(root, "migrate", "--dry-run").stdout
    refused = cli(root, "migrate", check=False)
    assert refused.returncode != 0 and "destructive" in refused.stderr
    cli(root, "migrate", "--allow-destructive")
    assert "000002_drop" in cli(root, "history").stdout
