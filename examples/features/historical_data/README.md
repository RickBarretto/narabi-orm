# Historical data transformations and verification

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.historical_data.app
```

The migration seeds Ada, adds and backfills a role, verifies the backfill, and then makes the column required. See initial.py for the migration steps.
