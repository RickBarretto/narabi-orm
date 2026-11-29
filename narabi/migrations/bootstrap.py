"""Create an initial schema atomically in an empty database."""

from ..schema import schema_statements
from .errors import MigrationError
from .executor import _migration_transaction, _validate_edits


async def load_schema(database, schema, *, record_baseline=None):
    schema.validate()
    _validate_edits(schema, (), allow_destructive=False)
    statements = schema_statements(
        {"tables": [table._definition() for table in schema.tables]}, database.backend,
    )
    async with _migration_transaction(database):
        if database.backend == "sqlite":
            objects = await database.execute(
                "SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1", fetch=True,
            )
        else:
            objects = await database.execute(
                "SELECT 1 FROM pg_depend AS d JOIN pg_namespace AS n ON d.refobjid = n.oid "
                "WHERE d.refclassid = 'pg_namespace'::regclass AND n.nspname = current_schema() LIMIT 1",
                fetch=True,
            )
        if objects:
            raise MigrationError("Schema loading requires an empty target")
        for statement in statements:
            await database.execute(statement)
        if record_baseline is not None:
            await record_baseline(database)
