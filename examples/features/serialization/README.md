Nested serialization and projections
====================================

Round-trip nested records through structured data and copy selected fields into
a smaller record.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.serialization.app
~~~~

The cart prints JSON with a nested line. The example checks reconstruction and
copying into a smaller data record.
