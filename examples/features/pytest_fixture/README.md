Isolated SQLite pytest fixture
==============================

Give each pytest test its own SQLite database so state from one test cannot
leak into another.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra test
uv run --no-sync python -m examples.features.pytest_fixture.app
~~~~

The `test` extra supplies pytest and the SQLite driver. Both tests pass with
independent SQLite files.

You can also run the sample suite directly with
`uv run --no-sync python -m pytest -q examples/features/pytest_fixture/fixture_demo.py`.
