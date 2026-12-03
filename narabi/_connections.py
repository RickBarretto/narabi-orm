"""Open backend connections and apply SQLite settings at point of use.

>>> _sqlite_wal_fixed((3, 51, 3))
True
"""

from contextlib import asynccontextmanager
from importlib import import_module


class MissingDriverError(RuntimeError):
    """A configured database driver is missing from the installation.

    >>> isinstance(MissingDriverError("missing driver"), RuntimeError)
    True
    """


def _load_driver(module, extra):
    """Import an optional driver and provide an install hint if it is missing.

    >>> _load_driver("narabi_missing_example_driver", "sqlite")
    Traceback (most recent call last):
    ...
    narabi._connections.MissingDriverError: Install narabi-orm[sqlite] to use narabi_missing_example_driver
    """
    try:
        return import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module:
            raise
        raise MissingDriverError(f"Install narabi-orm[{extra}] to use {module}") from error


class SQLiteWALRuntimeError(ValueError):
    """The runtime does not meet Narabi's WAL version requirement.

    >>> isinstance(SQLiteWALRuntimeError("unsupported runtime"), ValueError)
    True
    """


def _sqlite_wal_fixed(version):
    """Identify SQLite releases that include the WAL safety fix.

    >>> [_sqlite_wal_fixed(version) for version in [(3, 51, 2), (3, 51, 3)]]
    [False, True]
    """
    return (
        version >= (3, 51, 3)
        or (version[:2] == (3, 44) and version[2] >= 6)
        or (version[:2] == (3, 50) and version[2] >= 7)
    )


async def _sqlite_scalar(connection, sql):
    """Execute a query and read its first column.

    >>> from asyncio import run
    >>> async def example():
    ...     async with _sqlite_connection(":memory:") as connection:
    ...         assert await _sqlite_scalar(connection, "SELECT 2 + 3") == 5
    >>> run(example())
    """
    async with connection.execute(sql) as cursor:
        return (await cursor.fetchone())[0]


@asynccontextmanager
async def _sqlite_connection(target, *, migration=False, write=False, settings=None, inspect=False):
    """Apply SQLite connection settings and begin work when needed.

    >>> from asyncio import run
    >>> async def example():
    ...     async with _sqlite_connection(":memory:", settings={"busy_timeout_ms": 200}) as connection:
    ...         assert await _sqlite_scalar(connection, "PRAGMA busy_timeout") == 200
    >>> run(example())
    """
    driver = _load_driver("aiosqlite", "sqlite")
    settings = settings or {}
    wal = settings.get("journal_mode") == "wal"
    if wal:
        from sqlite3 import sqlite_version, sqlite_version_info

        if not _sqlite_wal_fixed(sqlite_version_info):
            raise SQLiteWALRuntimeError(
                f"SQLite {sqlite_version} cannot enable WAL. Use SQLite 3.51.3 or later, "
                "3.44.6 or later in the 3.44 series, or 3.50.7 or later in the 3.50 series."
            )
    async with driver.connect(target) as connection:
        if (timeout := settings.get("busy_timeout_ms")) is not None:
            await _sqlite_scalar(connection, f"PRAGMA busy_timeout = {timeout}")
        if wal and not inspect and await _sqlite_scalar(connection, "PRAGMA journal_mode") != "wal":
            if await _sqlite_scalar(connection, "PRAGMA journal_mode = WAL") != "wal":
                raise ValueError("SQLite did not enable WAL for the configured database")
        if (synchronous := settings.get("synchronous")) is not None:
            async with connection.execute(f"PRAGMA synchronous = {synchronous}"):
                pass
        foreign_keys = "OFF" if migration else "ON"
        async with connection.execute(f"PRAGMA foreign_keys = {foreign_keys}"):
            pass
        if not inspect:
            async with connection.execute("BEGIN IMMEDIATE" if migration or write else "BEGIN"):
                pass
        yield connection


@asynccontextmanager
async def _postgresql_connection(target):
    """Open a standalone PostgreSQL connection and close it on exit.

    >>> from types import SimpleNamespace
    >>> from unittest.mock import AsyncMock, patch
    >>> from asyncio import run
    >>> async def example():
    ...     connection = AsyncMock()
    ...     connect = AsyncMock(return_value=connection)
    ...     driver = SimpleNamespace(AsyncConnection=SimpleNamespace(connect=connect))
    ...     with patch("narabi._connections._load_driver", return_value=driver):
    ...         async with _postgresql_connection("postgresql://localhost/books") as active:
    ...             assert active is connection
    ...     connection.close.assert_awaited_once()
    >>> run(example())
    """
    driver = _load_driver("psycopg", "postgres")
    connection = await driver.AsyncConnection.connect(target)
    try:
        yield connection
    finally:
        await connection.close()
