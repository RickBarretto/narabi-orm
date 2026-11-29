Eager loading
=============

Load related rows in advance to avoid a separate lookup for each record when
reading relationships.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.eager_loading.app
~~~~

The example loads the collection and the inverse reference with include().
