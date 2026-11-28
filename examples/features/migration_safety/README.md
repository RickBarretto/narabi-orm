# Migration locking and destructive-operation review

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
python -m examples.features.migration_safety.app
```

Two concurrent migrations produce one history entry. A later table drop requires explicit approval before it can run on the disposable database.

Review destructive changes with `narabi migrate --dry-run`, then use `narabi migrate --allow-destructive` if the change is intended.
