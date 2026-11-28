# Classified fields and private serialization

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.privacy.app
```

The record representation redacts both fields. Default JSON includes the email and omits the token.
