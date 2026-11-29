Contributing to Narabi
======================

Set up the checkout
-------------------

Use Python 3.12 or newer and `uv`.

~~~~ sh
uv sync --locked --no-install-project --extra test --group examples
uv run --no-sync --with pyright==1.1.408 python -m unittest discover -s tests -v
~~~~

Run a focused suite while iterating, for example
`uv run --no-sync python -m unittest discover -s tests -p test_transactions.py -v`.
Add `--extra postgres` to synchronization and set `NARABI_TEST_POSTGRES` to a
disposable PostgreSQL 16 database for live checks.


Follow a change through the code
--------------------------------

 -  **Models and queries.** `narabi.models.core` interprets model annotations
    and attaches persistence methods. `narabi.query.relation` compiles an
    immutable relation to SQL and bindings. The selected `Database` supplies
    the dialect and owns the connection. Relationship code in
    `narabi.relations` uses the same model metadata.
 -  **Schema changes.** `narabi.migrations.models` extracts the declaration,
    while replay reconstructs the schema from migration files. The diff and
    generator produce editable changes. The history and executor layers verify
    migration checksums, lock the target, detect drift, and apply changes
    within a migration transaction.
 -  **Entry points.** `narabi.cli` wires commands to project configuration and
    public APIs. Drivers and IPython load when their features are used. See the
    [architecture decisions](docs/architecture.md) for rationale.

Keep tests near the subsystem they exercise. When adding a teaching example,
follow the existing `examples/features` layout for a focused capability or
`examples/domain` for a workflow spanning several capabilities. Give the
example a clean setup and a visible result.


Before opening a PR
-------------------

Use the [Tests workflow](.github/workflows/tests.yml) as the source of truth
for local parity. If packaging changes, build with `uv build --wheel` and
install the wheel outside the checkout. Run CLI help and the feature smoke
checks in clean core, SQLite, PostgreSQL, console, and all environments. Use
the [Examples workflow](.github/workflows/examples.yml) to find the commands
for domain and feature demos.

Make each commit describe one behavior change. In the PR, link the issue where
applicable and state what you ran, including any backend checks that were
unavailable.
