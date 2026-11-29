Lifecycle hooks
===============

React to field assignments, prepare data before saving, and run side effects
after commit.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.lifecycle_hooks.app
~~~~

The save hook trims input, the assignment hook records the edit, and the commit
hook fires after the transaction.
