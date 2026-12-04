"""SQLite connections, SQL dialect, and schema operations."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .connection import SQLiteConnection

if TYPE_CHECKING:
    from ...core._driver import Preview
    from ...core._sql import SQLBindings
    from ...core.database import Database
    from ...core.migrations.catalog import CatalogTable
    from ...core.migrations.diff import Change
    from ...core.migrations.planning import _Edit
    from ...core.migrations.schema import Column, Schema


class SQLiteDriver:
    """Provide SQLite dialect and catalog operations.

    Examples
    --------

        >>> SQLiteDriver().column_type("datetime")
        'TEXT'
    """

    name = "sqlite"
    label = "SQLite"
    placeholder = "?"
    parameter_limit = 999
    generic_plan = False
    allows_pool = False
    offset_without_limit = " LIMIT -1"
    contains_function = "INSTR"
    identity_before_primary = ""
    identity_after_primary = "AUTOINCREMENT"

    def configured_target(self, root: Path, target: str | Path) -> str | Path:
        """Resolve a file relative to the project root.

        Examples
        --------

            >>> from pathlib import Path
            >>> driver.configured_target(Path("/project"), "books.db").as_posix()
            '/project/books.db'
        """
        return target if target == ":memory:" else root / target

    def bind(self, target: str | Path, *, pool: bool, journal_mode: str | None, synchronous: str | None, busy_timeout_ms: int | None) -> SQLiteConnection:
        """Validate options and bind a target without loading aiosqlite.

        Examples
        --------

            >>> driver.bind(":memory:", pool=False, journal_mode=None,
            ...             synchronous=None, busy_timeout_ms=200).settings
            {'busy_timeout_ms': 200}
        """
        if type(pool) is not bool or pool:
            raise ValueError("pool must be a boolean and requires PostgreSQL when enabled")
        settings = {
            "journal_mode": journal_mode,
            "synchronous": synchronous,
            "busy_timeout_ms": busy_timeout_ms,
        }
        return SQLiteConnection(target, {key: value for key, value in settings.items() if value is not None})

    def encode_datetime(self, value: datetime) -> str:
        """Encode a normalized datetime for a SQLite text column.

        Examples
        --------

            >>> from datetime import UTC, datetime
            >>> driver.encode_datetime(datetime(2026, 1, 1, tzinfo=UTC))
            '2026-01-01T00:00:00.000000+00:00'
        """
        return value.isoformat(timespec="microseconds")

    def column_type(self, kind: str) -> str:
        """Return the SQLite type for a schema field.

        Examples
        --------

            >>> driver.column_type("datetime")
            'TEXT'
        """
        return "TEXT" if kind == "datetime" else kind.upper()

    def preview_add_column(self, column: Column) -> str | None:
        """Identify column constraints that require a table rebuild.

        Examples
        --------

            >>> from ...core.migrations.schema import Column
            >>> assert driver.preview_add_column(Column("title", "text")) is None
        """
        if column.unique or column.primary:
            return "SQLite requires a table rebuild to add this column constraint"
        return None

    def preview_change_column(self, table: str, old: Column, new: Column) -> Preview:
        """Defer column changes for table rebuild planning.

        Examples
        --------

            >>> from ...core.migrations.schema import Column
            >>> driver.preview_change_column("books", Column("pages", "integer"), Column("pages", "real"))
            ((), 'requires SQLite table rebuild planning')
        """
        return (), "requires SQLite table rebuild planning"

    def preview_drop_column(self, table: str, old: Column) -> Preview:
        """Defer column drops for table rebuild planning.

        Examples
        --------

            >>> from ...core.migrations.schema import Column
            >>> driver.preview_drop_column("books", Column("title", "text"))
            ((), 'requires SQLite table rebuild planning')
        """
        return (), "requires SQLite table rebuild planning"

    def preview_add_check(self, table: str, check: str) -> Preview:
        """Defer new CHECK constraints for table rebuild planning.

        Examples
        --------

            >>> driver.preview_add_check("books", "pages >= 0")
            ((), 'SQLite requires a table rebuild to add a check')
        """
        return (), "SQLite requires a table rebuild to add a check"

    async def explain(self, database: Database, sql: str, params: SQLBindings) -> list[tuple[Any, ...]]:
        """Read a query plan using native bindings.

        Examples
        --------

            >>> from asyncio import run
            >>> from ...core.database import Database
            >>> bool(run(driver.explain(Database("sqlite", ":memory:"), "SELECT ?", (1,))))
            True
        """
        return await database.execute(f"EXPLAIN QUERY PLAN {sql}", params, fetch=True)

    async def inspect_catalog(self, database: Database) -> list[CatalogTable]:
        """Read inference facts from an existing database file.

        Examples
        --------

            >>> from asyncio import run
            >>> from pathlib import Path
            >>> from tempfile import TemporaryDirectory
            >>> from ...core.database import Database
            >>> with TemporaryDirectory() as directory:
            ...     db = Database("sqlite", Path(directory) / "books.db")
            ...     _ = run(db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY)"))
            ...     assert run(driver.inspect_catalog(db))[0].name == "books"
        """
        from .catalog import inspect_catalog

        return await inspect_catalog(database)

    async def drift(self, database: Database, schema: Schema) -> tuple[Change, ...]:
        """Compare migrated schema with the live SQLite catalog.

        Examples
        --------

            >>> from asyncio import run
            >>> from ...core.database import Database
            >>> from ...core.migrations.schema import Schema
            >>> run(driver.drift(Database("sqlite", ":memory:"), Schema()))
            ()
        """
        from .drift import sqlite_drift

        return await sqlite_drift(database, schema)

    async def foreign_keys(self, database: Database, table: str, column: str) -> list[tuple[str, str]]:
        """Find the references for a single source column.

        Examples
        --------

            >>> from asyncio import run
            >>> from ...core.database import Database
            >>> run(driver.foreign_keys(Database("sqlite", ":memory:"), "books", "owner"))
            []
        """
        return await database.execute(
            'SELECT "table", "to" FROM pragma_foreign_key_list(?) WHERE "from" = ?', (table, column), fetch=True,
        )

    async def lock_migrations(self, database: Database) -> None:
        """The migration connection's BEGIN IMMEDIATE already holds the writer lock.

        Examples
        --------

            >>> from asyncio import run
            >>> from ...core.database import Database
            >>> async def probe():
            ...     db = Database("sqlite", ":memory:")
            ...     async with db.transaction(_migration=True):
            ...         assert await driver.lock_migrations(db) is None
            >>> run(probe())
        """

    async def history_exists(self, database: Database) -> bool:
        """Report whether a migration history table exists.

        Examples
        --------

            >>> from asyncio import run
            >>> from ...core.database import Database
            >>> run(driver.history_exists(Database("sqlite", ":memory:")))
            False
        """
        from ...core.migrations.schema import HISTORY_TABLE

        return bool(await database.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?", (HISTORY_TABLE,), fetch=True,
        ))

    async def has_schema_objects(self, database: Database) -> bool:
        """Report whether the database contains user-created schema objects.

        Examples
        --------

            >>> from asyncio import run
            >>> from ...core.database import Database
            >>> run(driver.has_schema_objects(Database("sqlite", ":memory:")))
            False
        """
        return bool(await database.execute(
            "SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1", fetch=True,
        ))

    @asynccontextmanager
    async def migration_edits(self, database: Database) -> AsyncGenerator[Callable[[_Edit], Awaitable[None]]]:
        """Apply schema edits and verify foreign keys before committing.

        Examples
        --------

            >>> from asyncio import run
            >>> from ...core.database import Database
            >>> from ...core.migrations.planning import _Edit
            >>> from ...core.migrations.schema import Column, Table
            >>> async def probe():
            ...     db = Database("sqlite", ":memory:")
            ...     async with db.transaction(_migration=True):
            ...         async with driver.migration_edits(db) as apply:
            ...             await apply(_Edit(None, Table("books", (Column("id", "integer", primary=True),))))
            ...         assert await driver.has_schema_objects(db)
            >>> run(probe())
        """
        from ...core.migrations.errors import MigrationError
        from .edits import apply_sqlite_edit

        yield partial(apply_sqlite_edit, database)
        if await database.execute("PRAGMA foreign_key_check", fetch=True):
            raise MigrationError("Migration would leave broken SQLite foreign keys")


driver = SQLiteDriver()
