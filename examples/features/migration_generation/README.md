# Diff models and generate migrations

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
python -m examples.features.migration_generation.app
```

The first diff previews a CREATE TABLE. After generating a migration, the diff is empty even before applying it.

In a configured project, run `narabi diff` and `narabi migration create initial`.
