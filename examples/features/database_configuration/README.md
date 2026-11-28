# Database configuration and selection

Load a database profile from TOML and use a second database explicitly.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.database_configuration.app
```

The configured path resolves relative to records.toml. A second Database opens independent storage.
