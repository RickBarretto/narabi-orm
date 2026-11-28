# Examples

From the repository root, install Narabi with SQLite support on Python 3.12 or later.

```sh
python -m pip install -e '.[sqlite]'
```

## Domain examples

- [Library lending](domain/library_lending/README.md)
- [Maintenance ticket API](domain/maintenance_api/README.md)
- [Supplier order import](domain/order_import/README.md)

## Feature examples

Each feature has a standalone runnable demo and instructions.

### Models and data

- [Data records and table persistence](features/persistence/README.md)
- [Generated defaults and IDs](features/defaults/README.md)
- [Conversion, normalization, and validation](features/validation/README.md)
- [Nested serialization and projections](features/serialization/README.md)
- [Classified fields and private serialization](features/privacy/README.md)
- [Generate model typing stubs](features/typing_stubs/README.md)

### Queries

- [Query filters and expressions](features/filtering/README.md)
- [Ordering and pagination](features/pagination/README.md)
- [Query aggregates](features/aggregates/README.md)
- [Composable query scopes](features/scopes/README.md)
- [References and relationships](features/relationships/README.md)
- [Eager loading](features/eager_loading/README.md)
- [SQL query projections](features/query_projection/README.md)

### Persistence

- [Database configuration and selection](features/database_configuration/README.md)
- [Transactions and rollback](features/transactions/README.md)
- [Change tracking and refresh](features/change_tracking/README.md)
- [Managed timestamps](features/timestamps/README.md)
- [Soft deletion and restore](features/soft_deletion/README.md)
- [Lifecycle hooks](features/lifecycle_hooks/README.md)

### Migrations

- [Offline migration replay](features/offline_replay/README.md)
- [Diff models and generate migrations](features/migration_generation/README.md)
- [Detect live schema drift](features/schema_drift/README.md)
- [Dry run and tracked migration apply](features/migration_apply/README.md)
- [Historical data transformations and verification](features/historical_data/README.md)
- [Rollback a reversible migration](features/migration_rollback/README.md)
- [Migration locking and destructive-operation review](features/migration_safety/README.md)

### Developer tools

- [Run a project seeder](features/seeding/README.md)
- [Project diagnostics](features/diagnostics/README.md)
- [Inventory classified fields](features/privacy_inventory/README.md)
- [Top-level await in the console](features/async_console/README.md)
- [Isolated SQLite pytest fixture](features/pytest_fixture/README.md)

## TOML schema quickstart

See the [installation and running instructions](../README.md#run-the-examples).
