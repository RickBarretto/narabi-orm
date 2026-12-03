"""Shared executable scenarios for related Narabi definitions."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from narabi import Database
from narabi._connections import MissingDriverError, _load_driver, _sqlite_wal_fixed
from narabi.database import database_for, default_database, identifier, use_database


def database_transactions():
    """Commit through a savepoint and restore state after a failed transaction."""

    async def run(path):
        database = Database("sqlite", path)
        await database.execute("CREATE TABLE entries (title TEXT)")
        callbacks = []

        async def committed():
            callbacks.append("committed")

        async with database.transaction():
            assert default_database() is database
            async with database.transaction():
                database._on_completion("entry", commit=committed)
                await database.execute(
                    f"INSERT INTO {identifier('entries')} VALUES (:title)", {"title": "first"},
                )
        try:
            async with database.transaction():
                database._on_rollback(lambda: callbacks.append("restored"))
                await database.execute("INSERT INTO entries VALUES (?)", ("second",))
                raise ValueError("abort")
        except ValueError as error:
            assert str(error) == "abort"
        assert await database.execute("SELECT title FROM entries", fetch=True) == [("first",)]
        assert callbacks == ["committed", "restored"]

    with TemporaryDirectory() as directory:
        asyncio.run(run(Path(directory) / "entries.sqlite3"))


def database_configuration():
    """Resolve a configured handle and preserve a record's database affinity."""
    with TemporaryDirectory() as directory, patch("narabi.database._default", None):
        config = Path(directory) / "narabi.toml"
        config.write_text('[database]\nbackend = "sqlite"\npath = "entries.sqlite3"\n')
        database = Database.from_config(config)
        use_database(database)
        assert default_database() is database
        assert database_for(SimpleNamespace(database=database), None) is database
        assert database.backend == "sqlite"


def database_connections():
    """Check lazy driver errors, SQLite diagnostics, and PostgreSQL pool lifecycle."""

    async def run():
        sqlite = Database("sqlite", ":memory:", busy_timeout_ms=200)
        _, _, configured, effective = await sqlite._sqlite_diagnostics(missing=False)
        assert configured["busy_timeout_ms"] == effective["busy_timeout_ms"] == 200
        pool = AsyncMock()
        postgres_driver = SimpleNamespace(AsyncConnectionPool=lambda *args, **kwargs: pool)
        with patch("narabi.database._load_driver", return_value=postgres_driver):
            postgres = Database("postgresql", "", pool=True)
            await postgres.open()
            await postgres.close()
        assert pool.open.await_count == pool.close.await_count == 1
        connection = AsyncMock()
        driver = SimpleNamespace(AsyncConnection=SimpleNamespace(connect=AsyncMock(return_value=connection)))
        from narabi._connections import _postgresql_connection

        with patch("narabi._connections._load_driver", return_value=driver):
            async with _postgresql_connection("postgresql://example/narabi") as acquired:
                assert acquired is connection
        connection.close.assert_awaited_once()

    assert _sqlite_wal_fixed((3, 51, 3))
    assert not _sqlite_wal_fixed((3, 51, 2))
    try:
        _load_driver("narabi_example_missing_driver", "postgres")
    except MissingDriverError as error:
        assert "narabi-orm[postgres]" in str(error)
    else:
        raise AssertionError("Expected an optional driver installation hint")
    asyncio.run(run())
