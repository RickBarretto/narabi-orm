Query filters and expressions
=============================

Combine a text match and a numeric comparison in one database query.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.filtering.app
~~~~

The combined expression matches only Pen.
