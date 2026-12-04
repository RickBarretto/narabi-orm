"""Open SQLite connections and apply their configured settings.

Apply SQLite pragmas before opening a transaction. Ordinary transactions
begin deferred. Migrations and explicit write intent acquire the writer
lock at the start.

Warnings
--------
WAL is opt-in and requires a SQLite library version with the WAL reset fix.
Check the SQLite runtime version independently of the Python version.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from attrs import define, field

from ...core._sql import execute_statement
from .._optional import load_driver

if TYPE_CHECKING:
    from attrs import Attribute

    from ...core._driver import SQLiteDiagnostics
    from ...core.database import Database

_WAL_FIXED_344_PATCH = 6
_WAL_FIXED_350_PATCH = 7
_MAX_BUSY_TIMEOUT_MS = 2_147_483_647


class SQLiteWALRuntimeError(ValueError):
    """The runtime does not meet Narabi's WAL version requirement.

    Examples
    --------

        >>> isinstance(SQLiteWALRuntimeError("unsupported runtime"), ValueError)
        True
    """


def _sqlite_wal_fixed(version: tuple[int, ...]) -> bool:
    """Identify SQLite releases that include the WAL safety fix.

    Examples
    --------

        >>> [_sqlite_wal_fixed(version) for version in [(3, 51, 2), (3, 51, 3)]]
        [False, True]
    """
    return (
        version >= (3, 51, 3)
        or (version[:2] == (3, 44) and version[2] >= _WAL_FIXED_344_PATCH)
        or (version[:2] == (3, 50) and version[2] >= _WAL_FIXED_350_PATCH)
    )


async def _sqlite_scalar(connection: Any, sql: str) -> Any:
    """Execute a query and read its first column.

    Examples
    --------

        >>> from asyncio import run
        >>> async def example():
        ...     async with _sqlite_connection(":memory:") as connection:
        ...         assert await _sqlite_scalar(connection, "SELECT 2 + 3") == 5
        >>> run(example())
    """
    async with connection.execute(sql) as cursor:
        return (await cursor.fetchone())[0]


async def _apply_pragmas(connection: Any, settings: dict[str, Any], *, wal: bool, inspect: bool, migration: bool) -> None:
    """Set connection pragmas before starting a SQLite transaction.

    Examples
    --------

        >>> from asyncio import run
        >>> from aiosqlite import connect
        >>> async def example():
        ...     async with connect(":memory:") as connection:
        ...         await _apply_pragmas(connection, {}, wal=False, inspect=False, migration=False)
        ...         assert await _sqlite_scalar(connection, "PRAGMA foreign_keys") == 1
        >>> run(example())
    """
    if (timeout := settings.get("busy_timeout_ms")) is not None:
        await _sqlite_scalar(connection, f"PRAGMA busy_timeout = {timeout}")
    if (
        wal and not inspect
        and await _sqlite_scalar(connection, "PRAGMA journal_mode") != "wal"
        and await _sqlite_scalar(connection, "PRAGMA journal_mode = WAL") != "wal"
    ):
        raise ValueError("SQLite did not enable WAL for the configured database")
    if (synchronous := settings.get("synchronous")) is not None:
        async with connection.execute(f"PRAGMA synchronous = {synchronous}"):
            pass
    foreign_keys = "OFF" if migration else "ON"
    async with connection.execute(f"PRAGMA foreign_keys = {foreign_keys}"):
        pass


@asynccontextmanager
async def _sqlite_connection(target: str | Path, *, migration: bool=False, write: bool=False, settings: dict[str, Any] | None=None, inspect: bool=False) -> AsyncGenerator[Any]:
    """Apply SQLite connection settings and begin work when needed.

    Examples
    --------

        >>> from asyncio import run
        >>> async def example():
        ...     async with _sqlite_connection(":memory:", settings={"busy_timeout_ms": 200}) as connection:
        ...         assert await _sqlite_scalar(connection, "PRAGMA busy_timeout") == 200
        >>> run(example())
    """
    driver = load_driver("aiosqlite", "sqlite")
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
        await _apply_pragmas(connection, settings, wal=wal, inspect=inspect, migration=migration)
        if not inspect:
            async with connection.execute("BEGIN IMMEDIATE" if migration or write else "BEGIN"):
                pass
        yield connection


@define(eq=False, repr=False, slots=False)
class SQLiteConnection:
    """Hold the target and options for a SQLite database handle.

    Examples
    --------

        >>> SQLiteConnection(":memory:", {}).allows_write_lock
        True
    """

    allows_write_lock = True
    execute = staticmethod(execute_statement)

    target: str | Path
    settings: dict = field()

    @settings.validator
    def _validate_settings(self, attribute: Attribute[dict[str, Any]], settings: dict[str, Any]) -> None:
        """Check connection settings before SQLite is loaded.

        Examples
        --------

            >>> SQLiteConnection(":memory:", {"journal_mode": "wal"})
            Traceback (most recent call last):
            ...
            ValueError: WAL requires a file-backed SQLite database
        """
        match settings:
            case {"journal_mode": mode} if mode not in (None, "wal"):
                raise ValueError("journal_mode must be wal")
            case {"journal_mode": "wal"} if str(self.target) == ":memory:":
                raise ValueError("WAL requires a file-backed SQLite database")
            case {"synchronous": mode} if mode not in (None, "normal", "full"):
                raise ValueError("synchronous must be normal or full")
            case {"busy_timeout_ms": timeout} if timeout is not None and (
                type(timeout) is not int or not 0 <= timeout <= _MAX_BUSY_TIMEOUT_MS
            ):
                raise ValueError("busy_timeout_ms must be an integer from 0 through 2147483647")

    @property
    def missing_file(self) -> bool:
        """Report whether a configured file has yet to be created.

        Examples
        --------

            >>> SQLiteConnection(":memory:", {}).missing_file
            False
        """
        return str(self.target) != ":memory:" and not Path(self.target).exists()

    @property
    def protected_paths(self) -> tuple[Path, ...]:
        """List paths to protect from schema-inference output.

        Examples
        --------

            >>> [path.name for path in SQLiteConnection("books.db", {}).protected_paths]
            ['books.db', 'books.db-wal', 'books.db-shm', 'books.db-journal']
        """
        if str(self.target) == ":memory:":
            return ()
        target = Path(self.target).resolve()
        return (target, *(target.with_name(target.name + suffix) for suffix in ("-wal", "-shm", "-journal")))

    async def open(self) -> None:
        """SQLite acquires connections on demand.

        Examples
        --------

            >>> from asyncio import run
            >>> assert run(SQLiteConnection(":memory:", {}).open()) is None
        """

    async def close(self) -> None:
        """Each SQLite connection closes at the end of its checkout.

        Examples
        --------

            >>> from asyncio import run
            >>> assert run(SQLiteConnection(":memory:", {}).close()) is None
        """

    def connect(self, *, migration: bool=False, write: bool=False) -> AbstractAsyncContextManager[Any]:
        """Create a checkout for one transaction.

        Examples
        --------

            >>> from asyncio import run
            >>> async def probe():
            ...     async with SQLiteConnection(":memory:", {}).connect() as connection:
            ...         assert connection.in_transaction
            >>> run(probe())
        """
        return _sqlite_connection(self.target, migration=migration, write=write, settings=self.settings)

    @staticmethod
    def commit_outcome_unknown(connection: Any) -> bool:
        """Treat a failed SQLite commit as rollback-capable.

        Examples
        --------

            >>> SQLiteConnection.commit_outcome_unknown(None)
            False
        """
        return False

    async def diagnostics(self, database: Database, *, missing: bool) -> SQLiteDiagnostics:
        """Read the SQLite version and effective connection settings.

        Examples
        --------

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
