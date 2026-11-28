"""Inputs: Two runners apply the same initial migration. A separate migration proposes
dropping the table.

Output: History records the initial migration once. The drop is refused until explicitly
approved.

Use the destructive flag only after inspecting the proposed changes and the data they
would remove.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import copyfile

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    # Start two independent CLI processes against the same SQLite file.
    with ThreadPoolExecutor(max_workers=2) as workers:
        attempts = [workers.submit(cli, root, "migrate") for _ in range(2)]
        for attempt in attempts:
            attempt.result()
    assert cli(root, "history").stdout.count("000001_initial") == 1

    # The proposed drop stays outside migrations until this review step.
    copyfile(root / "review" / "000002_drop.py", root / "migrations" / "000002_drop.py")
    assert "destructive" in cli(root, "migrate", "--dry-run").stdout
    refused = cli(root, "migrate", check=False)
    assert refused.returncode != 0 and "destructive" in refused.stderr
    cli(root, "migrate", "--allow-destructive")
    assert "000002_drop" in cli(root, "history").stdout
