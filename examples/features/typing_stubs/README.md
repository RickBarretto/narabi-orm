Generate model typing stubs
===========================

Generate a typing stub so editors and type checkers can see the methods Narabi
adds to a model.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.typing_stubs.app
~~~~

The command prints declarations for the example's checked-in model module and
checks that the generated stub contains its model and create method.

For your own importable models, run `narabi stubs app.models > app/models.pyi`.

See <pyproject.toml> for project settings and <models.py> for the model.
The demo runs a temporary copy of the project.
