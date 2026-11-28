# Managed timestamps

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.timestamps.app
```

An insert initializes both timestamps. Editing the note preserves created_at and updates updated_at.
