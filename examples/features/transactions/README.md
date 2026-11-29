Transactions and rollback
=========================

Group writes so successful work commits and aborted work leaves no partial data.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.transactions.app
~~~~

One transaction commits, and the deliberately aborted transaction leaves no row.
