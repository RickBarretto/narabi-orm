"""SQLite connections, SQL dialect, and schema operations.

>>> driver.placeholder
'?'
"""

from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from ...core._sql import execute_statement
from .connection import _sqlite_connection, _sqlite_scalar, _sqlite_wal_fixed


class SQLiteConnection:
    """Hold the target and options for a SQLite database handle.

    >>> SQLiteConnection(":memory:", {}).allows_write_lock
    True
    """

    allows_write_lock = True
    execute = staticmethod(execute_statement)

    def __init__(self, target, settings):
        """Store the target and settings for future checkouts.

        >>> SQLiteConnection(":memory:", {}).target
        ':memory:'
        """
        self.target = target
        self.settings = settings

    @property
    def missing_file(self):
        """Report whether a configured file has yet to be created.

        >>> SQLiteConnection(":memory:", {}).missing_file
        False
        """
        return str(self.target) != ":memory:" and not Path(self.target).exists()

    @property
    def protected_paths(self):
        """List paths to protect from schema-inference output.

        >>> [path.name for path in SQLiteConnection("books.db", {}).protected_paths]
        ['books.db', 'books.db-wal', 'books.db-shm', 'books.db-journal']
        """
        if str(self.target) == ":memory:":
            return ()
        target = Path(self.target).resolve()
        return (target, *(target.with_name(target.name + suffix) for suffix in ("-wal", "-shm", "-journal")))

    async def open(self):
        """SQLite acquires connections on demand.

        >>> from asyncio import run
        >>> assert run(SQLiteConnection(":memory:", {}).open()) is None
        """

    async def close(self):
        """Each SQLite connection closes at the end of its checkout.

        >>> from asyncio import run
        >>> assert run(SQLiteConnection(":memory:", {}).close()) is None
        """

    def connect(self, *, migration=False, write=False):
        """Create a checkout for one transaction.

        >>> from asyncio import run
        >>> async def probe():
        ...     async with SQLiteConnection(":memory:", {}).connect() as connection:
        ...         assert connection.in_transaction
        >>> run(probe())
        """
        return _sqlite_connection(self.target, migration=migration, write=write, settings=self.settings)

    @staticmethod
    def commit_outcome_unknown(connection):
        """Treat a failed SQLite commit as rollback-capable.

        >>> SQLiteConnection.commit_outcome_unknown(None)
        False
        """
        return False

    async def diagnostics(self, database, *, missing):
        """Read the SQLite version and effective connection settings.

        >>> from asyncio import run
        >>> connection = SQLiteConnection(":memory:", {"busy_timeout_ms": 200})
        >>> _, _, configured, effective = run(connection.diagnostics(None, missing=False))
        >>> configured["busy_timeout_ms"] == effective["busy_timeout_ms"] == 200
        True
        """
        from ...core._transactions import checkout_connection

        target = ":memory:" if missing else self.target
        async with checkout_connection(_sqlite_connection(target, settings=self.settings, inspect=True)) as connection:
            version = await _sqlite_scalar(connection, "SELECT sqlite_version()")
            effective = {}
            for key, pragma in (
                ("journal_mode", "journal_mode"),
                ("synchronous", "synchronous"),
                ("busy_timeout_ms", "busy_timeout"),
            ):
                effective[key] = await _sqlite_scalar(connection, f"PRAGMA {pragma}")
        effective["synchronous"] = ("off", "normal", "full", "extra")[effective["synchronous"]]
        return version, _sqlite_wal_fixed(tuple(map(int, version.split(".")))), self.settings, effective


class SQLiteDriver:
    """Provide SQLite dialect and catalog operations.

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

    def configured_target(self, root, target):
        """Resolve a file relative to the project root.

        >>> driver.configured_target(Path("/project"), "books.db").as_posix()
        '/project/books.db'
        """
        return target if target == ":memory:" else root / target

    def bind(self, target, *, pool, journal_mode, synchronous, busy_timeout_ms):
        """Validate options and bind a target without loading aiosqlite.

        >>> driver.bind(":memory:", pool=False, journal_mode=None,
        ...             synchronous=None, busy_timeout_ms=200).settings
        {'busy_timeout_ms': 200}
        """
        if type(pool) is not bool or pool:
            raise ValueError("pool must be a boolean and requires PostgreSQL when enabled")
        if journal_mode is not None and journal_mode != "wal":
            raise ValueError("journal_mode must be wal")
        if journal_mode == "wal" and str(target) == ":memory:":
            raise ValueError("WAL requires a file-backed SQLite database")
        if synchronous not in (None, "normal", "full"):
            raise ValueError("synchronous must be normal or full")
        if busy_timeout_ms is not None and (
            type(busy_timeout_ms) is not int or not 0 <= busy_timeout_ms <= 2_147_483_647
        ):
            raise ValueError("busy_timeout_ms must be an integer from 0 through 2147483647")
        settings = {
            "journal_mode": journal_mode,
            "synchronous": synchronous,
            "busy_timeout_ms": busy_timeout_ms,
        }
        return SQLiteConnection(target, {key: value for key, value in settings.items() if value is not None})

    def encode_datetime(self, value):
        """Encode a normalized datetime for a SQLite text column.

        >>> from datetime import UTC, datetime
        >>> driver.encode_datetime(datetime(2026, 1, 1, tzinfo=UTC))
        '2026-01-01T00:00:00.000000+00:00'
        """
        return value.isoformat(timespec="microseconds")

    def column_type(self, kind):
        """Return the SQLite type for a schema field.

        >>> driver.column_type("datetime")
        'TEXT'
        """
        return "TEXT" if kind == "datetime" else kind.upper()

    def preview_add_column(self, column):
        """Identify column constraints that require a table rebuild.

        >>> from ...core.migrations.schema import Column
        >>> assert driver.preview_add_column(Column("title", "text")) is None
        """
        if column.unique or column.primary:
            return "SQLite requires a table rebuild to add this column constraint"
        return None

    def preview_change_column(self, table, old, new):
        """Defer column changes for table rebuild planning.

        >>> from ...core.migrations.schema import Column
        >>> driver.preview_change_column("books", Column("pages", "integer"), Column("pages", "real"))
        ((), 'requires SQLite table rebuild planning')
        """
        return (), "requires SQLite table rebuild planning"

    def preview_drop_column(self, table, old):
        """Defer column drops for table rebuild planning.

        >>> from ...core.migrations.schema import Column
        >>> driver.preview_drop_column("books", Column("title", "text"))
        ((), 'requires SQLite table rebuild planning')
        """
        return (), "requires SQLite table rebuild planning"

    def preview_add_check(self, table, check):
        """Defer new CHECK constraints for table rebuild planning.

        >>> driver.preview_add_check("books", "pages >= 0")
        ((), 'SQLite requires a table rebuild to add a check')
        """
        return (), "SQLite requires a table rebuild to add a check"

    async def explain(self, database, sql, params):
        """Read a query plan using native bindings.

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> bool(run(driver.explain(Database("sqlite", ":memory:"), "SELECT ?", (1,))))
        True
        """
        return await database.execute(f"EXPLAIN QUERY PLAN {sql}", params, fetch=True)

    async def inspect_catalog(self, database):
        """Read inference facts from an existing database file.

        >>> from asyncio import run
        >>> from tempfile import TemporaryDirectory
        >>> from ...core.database import Database
        >>> with TemporaryDirectory() as directory:
        ...     db = Database("sqlite", Path(directory) / "books.db")
        ...     _ = run(db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY)"))
        ...     assert run(driver.inspect_catalog(db))[0].name == "books"
        """
        from .catalog import inspect_catalog

        return await inspect_catalog(database)

    async def drift(self, database, schema):
        """Compare migrated schema with the live SQLite catalog.

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> from ...core.migrations.schema import Schema
        >>> run(driver.drift(Database("sqlite", ":memory:"), Schema()))
        ()
        """
        from .drift import sqlite_drift

        return await sqlite_drift(database, schema)

    async def foreign_keys(self, database, table, column):
        """Find the references for a single source column.

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> run(driver.foreign_keys(Database("sqlite", ":memory:"), "books", "owner"))
        []
        """
        return await database.execute(
            'SELECT "table", "to" FROM pragma_foreign_key_list(?) WHERE "from" = ?', (table, column), fetch=True,
        )

    async def lock_migrations(self, database):
        """The migration connection's BEGIN IMMEDIATE already holds the writer lock.

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> async def probe():
        ...     db = Database("sqlite", ":memory:")
        ...     async with db.transaction(_migration=True):
        ...         assert await driver.lock_migrations(db) is None
        >>> run(probe())
        """

    async def history_exists(self, database):
        """Report whether a migration history table exists.

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> run(driver.history_exists(Database("sqlite", ":memory:")))
        False
        """
        from ...core.migrations.schema import HISTORY_TABLE

        return bool(await database.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?", (HISTORY_TABLE,), fetch=True,
        ))

    async def has_schema_objects(self, database):
        """Report whether the database contains user-created schema objects.

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> run(driver.has_schema_objects(Database("sqlite", ":memory:")))
        False
        """
        return bool(await database.execute(
            "SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1", fetch=True,
        ))

    @asynccontextmanager
    async def migration_edits(self, database):
        """Apply schema edits and verify foreign keys before committing.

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
