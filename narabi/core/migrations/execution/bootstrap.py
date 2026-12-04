"""Create an initial schema atomically in an empty database."""

from collections.abc import Awaitable, Callable

from ...database import Database
from ...schema import schema_statements
from ..errors import MigrationError
from ..schema import Schema
from .executor import _migration_transaction, _validate_edits


async def load_schema(
    database: Database, schema: Schema, *, record_baseline: Callable[[Database], Awaitable[None]] | None = None,
) -> None:
    schema.validate()
    _validate_edits(schema, (), allow_destructive=False)
    statements = schema_statements(
        {"tables": [table._definition() for table in schema.tables]}, database.backend,
    )
    async with _migration_transaction(database):
        if await database._driver.has_schema_objects(database):
            raise MigrationError("Schema loading requires an empty target")
        for statement in statements:
            await database.execute(statement)
        if record_baseline is not None:
            await record_baseline(database)
