# Dry run and tracked migration apply

Preview pending changes, apply them, and confirm that a repeated run keeps one history entry.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.migration_apply.app
```

The dry run previews the table without creating it. Applying twice leaves one recorded migration.

Run `narabi migrate --dry-run`, `narabi migrate`, and `narabi history` in your project.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history.
The demo runs a temporary copy of the project.
