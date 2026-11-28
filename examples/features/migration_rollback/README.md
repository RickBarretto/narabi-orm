# Rollback a reversible migration

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.migration_rollback.app
```

Rolling back an unused nullable column preserves the previously seeded row and returns the upgrade to pending status.

Use `narabi rollback` to reverse the most recent eligible migration.
