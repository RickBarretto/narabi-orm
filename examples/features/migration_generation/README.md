# Diff models and generate migrations

Compare model declarations with migration history and generate a Python migration to review.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.migration_generation.app
```

The first diff previews adding a nullable note to the existing table. After generating a migration, the diff is empty even before applying it.

In a configured project, run `narabi diff` and `narabi migration create add_note`.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history.
The demo runs a temporary copy of the project.
