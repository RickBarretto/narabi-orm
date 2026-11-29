Composable query scopes
=======================

Name common filters once and compose them, including filters that take
arguments.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.scopes.app
~~~~

An in-stock scope and a parameterized minimum-stock scope compose to find Pen.
See the shared Item model for their declarations.
