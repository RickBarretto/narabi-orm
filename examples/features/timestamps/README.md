Managed timestamps
==================

Let Narabi set creation and update times as a record is saved.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.timestamps.app
~~~~

An insert initializes both timestamps. Editing the note preserves created\_at
and updates updated\_at.
