# Rollback a reversible migration

Reverse an eligible schema change while preserving rows already in the database.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.migration_rollback.app
```

Rolling back an unused nullable column preserves the previously seeded row and returns the upgrade to pending status.

Use `narabi rollback` to reverse the most recent eligible migration.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history. The seeder lives in [seed_data.py](seed_data.py).
The demo runs a temporary copy of the project.
