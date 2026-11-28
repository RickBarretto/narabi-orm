# Generated defaults and IDs

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.defaults.app
```

Two notes get independent lists, UTC timestamps, and generated UUIDs. See the persistence demo for database-generated integer IDs.
