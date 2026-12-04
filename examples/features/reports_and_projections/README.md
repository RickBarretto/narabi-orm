Reports and synchronous projections
===================================

Read typed sales rows and keep a stored customer summary in the same
transaction as its orders.

From the repository root, use the [examples setup](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.reports_and_projections.app
~~~~

The demo applies a migration to a temporary database. It prints typed order
lines and grouped totals. An aborted write leaves customer 42's summary at
two orders and 2,000 cents.

See the [reporting guide](../../../docs/guides/reports-and-projections.md).
