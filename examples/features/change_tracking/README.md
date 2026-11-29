Change tracking and refresh
===========================

Inspect pending field edits, discard them, and reload values changed in the
database.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.change_tracking.app
~~~~

The script checks pending changes, discards them, and refreshes from an
external database update.
