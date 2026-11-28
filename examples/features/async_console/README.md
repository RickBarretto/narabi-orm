# Top-level await in the console

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.async_console.app
```

The script feeds a top-level await expression to the interactive console and checks that it prints one row.

To try it interactively, run `narabi console` in a configured project and enter an await expression for one of your models.
