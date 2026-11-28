# Query aggregates

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.aggregates.app
```

The script prints counts, sum, and average for the in-stock relation.
