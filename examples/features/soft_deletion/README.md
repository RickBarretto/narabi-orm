Soft deletion and restore
=========================

Hide a record from ordinary queries, restore it when needed, and purge it
explicitly.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.soft_deletion.app
~~~~

The note disappears from ordinary queries, can be restored, and is then
permanently deleted.
