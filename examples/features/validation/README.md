Conversion, normalization, and validation
=========================================

Convert and normalize imported values before checking field constraints and
business rules.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.validation.app
~~~~

The valid input passes after preparation. The invalid order prints a custom
name error and a quantity range error.
