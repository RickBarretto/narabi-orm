"""Select a database and execute statements through its transactions.

A database handle binds a target to a driver. Models can select a handle
explicitly, inherit one from the owning transaction, or use the configured
profile. This keeps the same model usable with different database targets.

Notes
-----
Pooling changes how connections are acquired. The transaction layer still
controls which task owns a checked-out connection.
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Self, cast

import attrs

from ._driver import resolve_driver
from ._sql import SQLBindings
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


@attrs.frozen
class SqliteSettings:
    """Connection options for SQLite."""

    journal_mode: str | None = None
    synchronous: str | None = None
    busy_timeout_ms: int | None = None


@attrs.frozen
class PostgresSettings:
    """Connection options for PostgreSQL."""

    pool: bool = False


type DatabaseSettings = SqliteSettings | PostgresSettings


class Database:
    """Own connections and transaction state for one configured backend.

    Examples
    --------

        >>> db = Database("sqlite", ":memory:")
        >>> db.backend, db.placeholder
        ('sqlite', '?')
    """
    def __init__(  # noqa: PLR0913
        self,
        backend: str,
        database: str | Path,
        *,
        pool: bool = False,
        journal_mode: str | None = None,
        synchronous: str | None = None,
        busy_timeout_ms: int | None = None,
    ) -> None:
        """Validate backend options and initialize a database handle.

        Examples
        --------

            >>> Database("postgresql", "").placeholder
            '%s'
        """
        if type(pool) is not bool:
            raise ValueError("pool must be a boolean and requires PostgreSQL when enabled")
        self._driver = resolve_driver(backend)
        settings: DatabaseSettings
        if backend == "sqlite":
            if pool:
                raise ValueError("pool must be a boolean and requires PostgreSQL when enabled")
            settings = SqliteSettings(
                journal_mode=journal_mode, synchronous=synchronous, busy_timeout_ms=busy_timeout_ms,
            )
        else:
            if any(value is not None for value in (journal_mode, synchronous, busy_timeout_ms)):
                raise ValueError("journal_mode, synchronous and busy_timeout_ms require SQLite")
            settings = PostgresSettings(pool=pool)
        self._connection = self._driver.bind(database, settings)
        self.backend = backend
        self.database = database
        self.placeholder = self._driver.placeholder
        self._sandbox_owner = None
        self._active: ContextVar[_Transaction | None] = ContextVar("record_connection", default=None)

    @classmethod
    def from_config(cls, path: str | Path | None = None, *, profile: str | None = None) -> Self:
        """Resolve a named profile from the project configuration.

        Examples
        --------

            >>> from tempfile import TemporaryDirectory
            >>> with TemporaryDirectory() as directory:
            ...     config = Path(directory) / "narabi.toml"
            ...     _ = config.write_text('[database]\\nbackend = "sqlite"\\npath = "books.db"\\n')
            ...     db = Database.from_config(config)
            >>> db.database.name
            'books.db'
        """
        from .project import Project

        return cast(Self, Project.load(path).database(profile=profile, allow_pool=True, database_class=cls))

    async def open(self) -> None:
        """Start the configured connection pool and wait for a connection.

        Examples
        --------

            >>> from asyncio import run
            >>> run(Database("sqlite", ":memory:").open()) is None
            True
        """
        await self._connection.open()

    async def close(self) -> None:
        """Release backend resources during application shutdown.

        Examples
        --------

            >>> from asyncio import run
            >>> run(Database("sqlite", ":memory:").close()) is None
            True
        """
        await self._connection.close()

    def _connect(self, *, migration: bool = False, write: bool = False) -> AbstractAsyncContextManager[Any]:
        """Acquire the driver's connection for this operation.

        Examples
        --------

            >>> from asyncio import run
            >>> db = Database("sqlite", ":memory:")
            >>> async def example():
            ...     async with db._connect() as connection:
            ...         assert connection.in_transaction
            >>> run(example())
        """
        return self._connection.connect(migration=migration, write=write)

    _checkout = staticmethod(checkout_connection)
    _savepoint = run_savepoint

    @asynccontextmanager
    async def transaction(self, *, write: bool = False, _migration: bool = False) -> AsyncGenerator[Self]:
        """Start a transaction, optionally acquiring SQLite's writer lock up front.

        Examples
        --------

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
    async def _operation(self) -> AsyncGenerator[None]:
        """Reuse the owning transaction or start one for the operation.

        Examples
        --------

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

    def _on_completion(self, key: object, *, commit: Callable[[], Awaitable[None]] | None = None,
                       rollback: Callable[[], Awaitable[None]] | None = None) -> None:
        """Register one set of completion callbacks for the given key.

        Examples
        --------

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

    def _on_rollback(self, restore: Callable[[], None]) -> None:
        """Register in-memory state restoration for an active transaction.

        Examples
        --------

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

    async def execute(self, sql: str, params: SQLBindings = (), *, fetch: bool = False) -> Any:
        """Execute SQL with native placeholders and optionally return rows.

        Examples
        --------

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

    async def _execute(self, connection: Any, sql: str, params: SQLBindings = (), *, fetch: bool = False) -> Any:
        """Execute a statement on the connection owned by this transaction.

        Examples
        --------

            >>> from asyncio import run
            >>> db = Database("sqlite", ":memory:")
            >>> run(db.execute("SELECT 1", fetch=True))
            [(1,)]
        """
        return await self._connection.execute(connection, sql, params, fetch=fetch)


_default: Database | None = None
_configured = {}


def use_database(database: Database | None) -> None:
    """Set the fallback database for records without a bound connection.

    Examples
    --------

        >>> from unittest.mock import patch
        >>> db = Database("sqlite", ":memory:")
        >>> with patch("narabi.core.database._default", None):
        ...     use_database(db)
        ...     assert default_database() is db
    """
    global _default
    _default = database


def default_database() -> Database:
    """Resolve the task transaction, explicit default, or configured profile.

    Examples
    --------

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


def database_for(state: Any, requested: Database | None) -> Database:
    """Select a database while preserving the database affinity of a record.

    Examples
    --------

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
