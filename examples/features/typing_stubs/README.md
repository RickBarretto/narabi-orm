# Generate model typing stubs

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
python -m examples.features.typing_stubs.app
```

The command prints declarations for a temporary model module and checks that the generated stub contains its model and create method.

For your own importable models, run `narabi stubs app.models > app/models.pyi`.
