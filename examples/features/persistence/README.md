Data records and table persistence
==================================

Use a plain data record as input, then create, update, load, and delete a
persistent model.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.persistence.app
~~~~

A plain data record supplies the fields for a table record. The script verifies
create, update, lookup, and deletion.
