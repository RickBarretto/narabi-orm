Ordering and pagination
=======================

Sort query results before selecting a page with a slice.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.pagination.app
~~~~

The slice skips the highest-stock item and prints Pencil and Notebook.
