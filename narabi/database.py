"""Select a database and execute statements through its transactions.

>>> from asyncio import run
>>> db = Database("sqlite", ":memory:")
>>> run(db.execute("SELECT ? + ?", (2, 3), fetch=True))
[(5,)]
"""

import os
from asyncio import Lock
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path

from ._connections import (
    MissingDriverError as MissingDriverError,
)
from ._connections import (
    SQLiteWALRuntimeError as SQLiteWALRuntimeError,
)
from ._connections import (
    _load_driver,
    _postgresql_connection,
    _sqlite_connection,
    _sqlite_scalar,
)
from ._connections import (
    _sqlite_wal_fixed as _sqlite_wal_fixed,
)
from ._sql import execute_statement
from ._sql import identifier as identifier
from ._transactions import (
    _contextual_transaction,
    _DriverOperation,
    _owned_transaction,
    checkout_connection,
    run_savepoint,
    run_transaction,
)
from ._transactions import (
    _Transaction as _Transaction,
)


class Database:
    """Own connections and transaction state for one configured backend.

    >>> db = Database("sqlite", ":memory:")
    >>> db.backend, db.placeholder
    ('sqlite', '?')
    """
    def __init__(self, backend, database, *, pool=False, journal_mode=None,
                 synchronous=None, busy_timeout_ms=None):
        """Validate backend options and initialize a database handle.

        >>> Database("postgresql", "").placeholder
        '%s'
        """
        if type(pool) is not bool or (pool and backend != "postgresql"):
            raise ValueError("pool must be a boolean and requires PostgreSQL when enabled")
        if backend not in ("sqlite", "postgresql"):
            raise ValueError(f"Unsupported backend: {backend}")
        sqlite_settings = {
            "journal_mode": journal_mode,
            "synchronous": synchronous,
            "busy_timeout_ms": busy_timeout_ms,
        }
        self._sqlite_settings = {key: value for key, value in sqlite_settings.items() if value is not None}
        if backend != "sqlite" and self._sqlite_settings:
            raise ValueError("journal_mode, synchronous and busy_timeout_ms require SQLite")
        if journal_mode is not None and journal_mode != "wal":
            raise ValueError("journal_mode must be wal")
        if journal_mode == "wal" and str(database) == ":memory:":
            raise ValueError("WAL requires a file-backed SQLite database")
        if synchronous not in (None, "normal", "full"):
            raise ValueError("synchronous must be normal or full")
        if busy_timeout_ms is not None and (
            type(busy_timeout_ms) is not int or not 0 <= busy_timeout_ms <= 2_147_483_647
        ):
            raise ValueError("busy_timeout_ms must be an integer from 0 through 2147483647")
        self._pool_enabled = pool
        self._pool = None
        self._pool_lock = Lock() if pool else None
        self.backend = backend
        self.database = database
        self.placeholder = "?" if backend == "sqlite" else "%s"
        self._sandbox_owner = None
        self._active = ContextVar("record_connection", default=None)

    @classmethod
    def from_config(cls, path=None, *, profile=None):
        """Resolve a named profile from the project configuration.

        >>> from tempfile import TemporaryDirectory
        >>> with TemporaryDirectory() as directory:
        ...     config = Path(directory) / "narabi.toml"
        ...     _ = config.write_text('[database]\\nbackend = "sqlite"\\npath = "books.db"\\n')
        ...     db = Database.from_config(config)
        >>> db.database.name
        'books.db'
        """
        from .project import Project

        return Project.load(path).database(profile=profile, allow_pool=True, database_class=cls)

    async def _sqlite_diagnostics(self, *, missing):
        """Read SQLite version and effective connection settings.

        >>> from asyncio import run
        >>> db = Database("sqlite", ":memory:", busy_timeout_ms=200)
        >>> _, _, configured, effective = run(db._sqlite_diagnostics(missing=False))
        >>> configured["busy_timeout_ms"] == effective["busy_timeout_ms"] == 200
        True
        """
        settings = self._sqlite_settings
        target = ":memory:" if missing else self.database
        async with self._checkout(_sqlite_connection(target, settings=settings, inspect=True)) as connection:
            version = await _sqlite_scalar(connection, "SELECT sqlite_version()")
            effective = {}
            for key, pragma in (
                ("journal_mode", "journal_mode"),
                ("synchronous", "synchronous"),
                ("busy_timeout_ms", "busy_timeout"),
            ):
                effective[key] = await _sqlite_scalar(connection, f"PRAGMA {pragma}")
        effective["synchronous"] = ("off", "normal", "full", "extra")[effective["synchronous"]]
        return version, _sqlite_wal_fixed(tuple(map(int, version.split(".")))), settings, effective

    async def open(self):
        """Start the configured PostgreSQL pool and wait for a connection.

        >>> from asyncio import run
        >>> async def example():
        ...     db = Database("sqlite", ":memory:")
        ...     await db.open()
        ...     assert db._pool is None
        >>> run(example())
        """
        if self._pool_lock is None:
            return
        async with self._pool_lock:
            if self._pool is not None:
                return
            _load_driver("psycopg", "postgres")
            driver = _load_driver("psycopg_pool", "postgres")
            pool = driver.AsyncConnectionPool(self.database, open=False)
            try:
                await pool.open(wait=True)
            except BaseException:
                await pool.close()
                raise
            self._pool = pool

    async def close(self):
        """Close the PostgreSQL pool during application shutdown.

        >>> from asyncio import run
        >>> async def example():
        ...     db = Database("sqlite", ":memory:")
        ...     await db.close()
        ...     assert db._pool is None
        >>> run(example())
        """
        if self._pool_lock is None:
            return
        async with self._pool_lock:
            pool, self._pool = self._pool, None
            if pool is not None:
                await pool.close()

    @asynccontextmanager
    async def _connect(self, *, migration=False, write=False):
        """Acquire a pooled or standalone connection for this operation.

        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     async with db._connect() as connection:
        ...         assert connection.in_transaction
        >>> run(example())
        """
        if self._pool_enabled:
            if self._pool is None:
                raise RuntimeError("Open the PostgreSQL pool before using the database")
            pool = self._pool
            connection = await pool.getconn()
            try:
                yield connection
            finally:
                await pool.putconn(connection)
        elif self.backend == "sqlite":
            async with _sqlite_connection(
                self.database, migration=migration, write=write, settings=self._sqlite_settings,
            ) as connection:
                yield connection
        else:
            async with _postgresql_connection(self.database) as connection:
                yield connection

    _checkout = staticmethod(checkout_connection)
    _savepoint = run_savepoint

    @asynccontextmanager
    async def transaction(self, *, write=False, _migration=False):
        """Start a transaction, optionally acquiring SQLite's writer lock up front.

        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     async with db.transaction() as active:
        ...         assert active is db
        ...         assert await db.execute("SELECT 1", fetch=True) == [(1,)]
        >>> run(example())
        """
        async with run_transaction(self, write=write, migration=_migration):
            yield self

    @asynccontextmanager
    async def _operation(self):
        """Reuse the owning transaction or start one for the operation.

        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     async with db.transaction():
        ...         outer = db._active.get()
        ...         async with db._operation():
        ...             assert db._active.get() is outer
        >>> run(example())
        """
        if _owned_transaction(self._active) is not None:
            yield
        else:
            async with self.transaction():
                yield

    def _on_completion(self, key, *, commit=None, rollback=None):
        """Register one set of completion callbacks for the given key.

        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     commits = []
        ...     async def record_commit():
        ...         commits.append("committed")
        ...     async with db.transaction():
        ...         db._on_completion("entry", commit=record_commit)
        ...     assert commits == ["committed"]
        >>> run(example())
        """
        transaction = _owned_transaction(self._active)
        if transaction is None:
            raise RuntimeError("Completion hooks require an active transaction")
        transaction.completion.setdefault(key, (commit, rollback))

    def _on_rollback(self, restore):
        """Register in-memory state restoration for an active transaction.

        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     restored = []
        ...     try:
        ...         async with db.transaction():
        ...             db._on_rollback(lambda: restored.append(True))
        ...             raise ValueError("abort")
        ...     except ValueError:
        ...         assert restored == [True]
        >>> run(example())
        """
        transaction = _owned_transaction(self._active)
        if transaction is not None:
            transaction.undo.append(restore)

    async def execute(self, sql, params=(), *, fetch=False):
        """Execute SQL with native placeholders and optionally return rows.

        >>> from asyncio import run
        >>> db = Database("sqlite", ":memory:")
        >>> run(db.execute("SELECT ? + ?", (2, 3), fetch=True))
        [(5,)]
        """
        transaction = _owned_transaction(self._active)
        if transaction is None:
            async with self.transaction():
                return await self.execute(sql, params, fetch=fetch)
        if isinstance(params, (tuple, list)) and params:
            from .models.enums import EnumBinding, resolve_bindings

            if any(isinstance(param, EnumBinding) for param in params):
                params = await resolve_bindings(self, params)
        operation = _DriverOperation()
        try:
            result = await operation.wait(self._execute(transaction.connection, sql, params, fetch=fetch))
        finally:
            if operation.cancelled is not None:
                transaction.rollback_only = True
                operation.check()
        return result

    _execute = staticmethod(execute_statement)


_default = None
_configured = {}


def use_database(database):
    """Set the fallback database for records without a bound connection.

    >>> from unittest.mock import patch
    >>> db = Database("sqlite", ":memory:")
    >>> with patch("narabi.database._default", None):
    ...     use_database(db)
    ...     assert default_database() is db
    """
    global _default
    _default = database


def default_database():
    """Resolve the task transaction, explicit default, or configured profile.

    >>> db = Database("sqlite", ":memory:")
    >>> from asyncio import run
    >>> async def example():
    ...     async with db.transaction():
    ...         assert default_database() is db
    >>> run(example())
    """
    transaction = _owned_transaction(_contextual_transaction)
    if transaction is not None:
        return transaction.database
    if _default is not None:
        return _default
    key = (Path.cwd(), os.getenv("NARABI_ENV", "dev"))
    if key not in _configured:
        _configured[key] = Database.from_config()
    return _configured[key]


def database_for(state, requested):
    """Select a database while preserving the database affinity of a record.

    >>> from types import SimpleNamespace
    >>> db = Database("sqlite", ":memory:")
    >>> database_for(SimpleNamespace(database=db), None) is db
    True
    """
    if state is None:
        return requested if requested is not None else default_database()
    if requested is not None and requested is not state.database:
        raise ValueError("Record belongs to another database")
    return state.database
