SQL query projections
=====================

Fetch selected columns directly into a lightweight data record.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.query_projection.app
~~~~

The database query projects only the name column into a standalone Label record.
