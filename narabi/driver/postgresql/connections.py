"""Manage PostgreSQL connections and optional pools.

Acquire direct or pooled PostgreSQL connections through the same driver
interface. Pooling lets callers reuse connections while each checkout
retains the transaction ownership rules defined by core.
"""

from __future__ import annotations

from asyncio import Lock
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import attrs

from ...core._sql import execute_statement
from .._optional import load_driver

if TYPE_CHECKING:
    from ...core.database import Database


@asynccontextmanager
async def _postgresql_connection(target: str | Path) -> AsyncGenerator[Any]:
    """Open a standalone PostgreSQL connection and close it on exit.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock, patch
        >>> from asyncio import run
        >>> async def example():
        ...     connection = AsyncMock()
        ...     connect = AsyncMock(return_value=connection)
        ...     driver = SimpleNamespace(AsyncConnection=SimpleNamespace(connect=connect))
        ...     with patch("narabi.driver.postgresql.connections.load_driver", return_value=driver):
        ...         async with _postgresql_connection("postgresql://localhost/books") as active:
        ...             assert active is connection
        ...     connection.close.assert_awaited_once()
        >>> run(example())
    """
    driver = load_driver("psycopg", "postgres")
    connection = await driver.AsyncConnection.connect(target)
    try:
        yield connection
    finally:
        await connection.close()


@attrs.define(eq=False, repr=False, slots=False, match_args=False)
class PostgreSQLConnections:
    """Hold the target and optional pool for a PostgreSQL database handle.

    Examples
    --------

        >>> handle = PostgreSQLConnections("dbname=books", pool=True)
        >>> handle.allows_write_lock
        False
        >>> assert handle._pool is None
    """

    target: str | Path
    _pool_enabled: bool = attrs.field(alias="pool", kw_only=True)
    _pool: Any = attrs.field(default=None, init=False)
    _pool_lock: Lock | None = attrs.field(init=False)

    allows_write_lock = False
    execute = staticmethod(execute_statement)

    def __attrs_post_init__(self) -> None:
        self._pool_lock = Lock() if self._pool_enabled else None

    @property
    def missing_file(self) -> bool:
        """A PostgreSQL DSN does not point to a database file.

        Examples
        --------

            >>> PostgreSQLConnections("dbname=books", pool=False).missing_file
            False
        """
        return False

    @property
    def protected_paths(self) -> tuple[Path, ...]:
        """PostgreSQL manages its files outside the project.

        Examples
        --------

            >>> PostgreSQLConnections("dbname=books", pool=False).protected_paths
            ()
        """
        return ()

    @staticmethod
    def commit_outcome_unknown(connection: Any) -> bool:
        """A disconnected server may have committed before the client saw the result.

        Examples
        --------

            >>> from types import SimpleNamespace
            >>> PostgreSQLConnections.commit_outcome_unknown(SimpleNamespace(closed=True))
            True
        """
        return connection.closed

    async def open(self) -> None:
        """Start the configured PostgreSQL pool and wait for a connection.

        Examples
        --------

            >>> from asyncio import run
            >>> from unittest.mock import AsyncMock, Mock, patch
            >>> pool = AsyncMock()
            >>> with patch("narabi.driver.postgresql.connections.load_driver") as load:
            ...     load.return_value.AsyncConnectionPool = Mock(return_value=pool)
            ...     run(PostgreSQLConnections("dbname=books", pool=True).open())
            >>> assert pool.open.await_count == 1
            >>> pool.open.assert_awaited_once_with(wait=True)
        """
        if self._pool_lock is None:
            return
        async with self._pool_lock:
            if self._pool is not None:
                return
            load_driver("psycopg", "postgres")
            driver = load_driver("psycopg_pool", "postgres")
            pool = driver.AsyncConnectionPool(self.target, open=False)
            try:
                await pool.open(wait=True)
            except BaseException:
                await pool.close()
                raise
            self._pool = pool

    async def close(self) -> None:
        """Close the PostgreSQL pool during application shutdown.

        Examples
        --------

            >>> from asyncio import run
            >>> from unittest.mock import AsyncMock
            >>> handle = PostgreSQLConnections("dbname=books", pool=True)
            >>> pool = handle._pool = AsyncMock()
            >>> run(handle.close())
            >>> pool.close.assert_awaited_once()
            >>> assert handle._pool is None
        """
        if self._pool_lock is None:
            return
        async with self._pool_lock:
            pool, self._pool = self._pool, None
            if pool is not None:
                await pool.close()

    @asynccontextmanager
    async def connect(self, *, migration: bool=False, write: bool=False) -> AsyncGenerator[Any]:
        """Acquire a pooled or standalone connection for this operation.

        Examples
        --------

            >>> from asyncio import run
            >>> async def example():
            ...     async with PostgreSQLConnections("dbname=books", pool=True).connect():
            ...         pass
            >>> run(example())
            Traceback (most recent call last):
            ...
            RuntimeError: Open the PostgreSQL pool before using the database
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
        else:
            async with _postgresql_connection(self.target) as connection:
                yield connection


    async def diagnostics(self, database: Database, *, missing: bool) -> None:
        """Check that the configured server responds.

        Examples
        --------

            >>> from asyncio import run
            >>> from unittest.mock import AsyncMock
            >>> handle = PostgreSQLConnections("dbname=books", pool=False)
            >>> database = AsyncMock()
            >>> run(handle.diagnostics(database, missing=False))
            >>> assert database.execute.await_count == 1
            >>> database.execute.assert_awaited_once_with("SELECT 1")
        """
        await database.execute("SELECT 1")
