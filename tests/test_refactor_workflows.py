"""Run public workflows spanning the refactored modules."""

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from relation_docstring_examples import relation_queries

from narabi import Database
from narabi.database import database_for, default_database, identifier, use_database
from narabi.driver._optional import MissingDriverError, load_driver
from narabi.driver.sqlite.connection import _sqlite_wal_fixed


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
    with TemporaryDirectory() as directory, patch("narabi.core.database._default", None):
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
        _, _, configured, effective = await sqlite._connection.diagnostics(sqlite, missing=False)
        assert configured["busy_timeout_ms"] == effective["busy_timeout_ms"] == 200
        pool = AsyncMock()
        postgres_driver = SimpleNamespace(AsyncConnectionPool=lambda *args, **kwargs: pool)
        with patch("narabi.driver.postgresql.connections.load_driver", return_value=postgres_driver):
            postgres = Database("postgresql", "", pool=True)
            await postgres.open()
            await postgres.close()
        assert pool.open.await_count == pool.close.await_count == 1
        connection = AsyncMock()
        driver = SimpleNamespace(AsyncConnection=SimpleNamespace(connect=AsyncMock(return_value=connection)))
        from narabi.driver.postgresql.connections import _postgresql_connection

        with patch("narabi.driver.postgresql.connections.load_driver", return_value=driver):
            async with _postgresql_connection("postgresql://example/narabi") as acquired:
                assert acquired is connection
        connection.close.assert_awaited_once()

    assert _sqlite_wal_fixed((3, 51, 3))
    assert not _sqlite_wal_fixed((3, 51, 2))
    try:
        load_driver("narabi_example_missing_driver", "postgres")
    except MissingDriverError as error:
        assert "narabi-orm[postgres]" in str(error)
    else:
        raise AssertionError("Expected an optional driver installation hint")
    asyncio.run(run())


def model_declaration_and_persistence():
    """Declare a model, query its saved rows, and verify state across writes."""
    from narabi import Increment, Primary, record, table

    @record
    class InventoryLabel:
        title: str

    @table.timestamps.soft_delete(name="inventory", optimistic_lock=True)
    class InventoryItem:
        id: Primary[int] = Increment()
        title: str
        quantity: int

    async def run(database):
        await database.execute(
            "CREATE TABLE inventory (id INTEGER PRIMARY KEY, title TEXT NOT NULL UNIQUE, "
            "quantity INTEGER NOT NULL, created_at TEXT, updated_at TEXT, deleted_at TEXT, "
            "version INTEGER NOT NULL DEFAULT 1)"
        )
        item = await InventoryItem.create(title="paper", quantity=2, db=database)
        assert item.persisted and item.created_at == item.updated_at and item.version == 1
        assert await InventoryItem.bulk_insert([{"title": "pen", "quantity": 3}], db=database) == 1
        assert await InventoryItem.bulk_upsert(
            [{"title": "pen", "quantity": 5}], conflict="title", update="quantity", db=database,
        ) == 1
        assert await InventoryItem.where(db=database, title="pen").first() == await InventoryItem.find_by(
            title="pen", db=database,
        )
        assert (await InventoryItem.find(item.id, db=database)) == item
        assert [row.title for row in await InventoryItem.order_by("title", db=database)] == ["paper", "pen"]
        async with database.transaction():
            assert await InventoryItem.count == 2
            assert await InventoryItem.exists
            assert len(await InventoryItem.all) == 2
        assert await InventoryItem.sum("quantity", db=database) == 7
        assert await InventoryItem.avg("quantity", db=database) == 3.5
        labels = await InventoryItem.select(InventoryLabel, db=database)
        assert sorted(label.title for label in labels) == ["paper", "pen"]

        loaded = await InventoryItem.require(item.id, db=database)
        loaded.quantity = 9
        assert loaded.changed and loaded.changes == {"quantity": (2, 9)}
        loaded.discard_changes()
        assert loaded.quantity == 2 and not loaded.changed

        try:
            async with database.transaction():
                await loaded.update(quantity=6)
                await item.refresh()
                assert item.quantity == 6 and item.version == 2
                raise RuntimeError("cancel the transaction")
        except RuntimeError as error:
            assert str(error) == "cancel the transaction"
        assert item.quantity == 2 and item.version == 1
        assert loaded.changes == {"quantity": (2, 6)}
        assert await item.delete()
        assert await InventoryItem.find(item.id, db=database) is None
        await item.refresh()
        assert item.deleted_at is not None
        assert await item.restore()
        assert await item.destroy() and item.id is None and not item.persisted

    with TemporaryDirectory() as directory:
        database = Database("sqlite", Path(directory) / "inventory.sqlite3")
        asyncio.run(run(database))


def sqlite_migration_edits():
    """Replay a migration and rebuild an altered table with its data intact."""
    from types import ModuleType

    from narabi.migrations import apply_migrations, replay, sqlite_drift

    create = ModuleType("create_entries")
    exec('''
from narabi import Primary, migrate

@migrate
async def entries(query):
    async with query.create("entries") as table:
        table.add("id", Primary[int])
        table.add("title", str)
''', vars(create))
    upgrade = ModuleType("rename_title")
    exec('''
from narabi import migrate

@migrate
async def rename_title(query):
    async with query.table("entries") as table:
        table.rename("title", to="label")
        table.unique("label")
''', vars(upgrade))

    async def run(path):
        database = Database("sqlite", path)
        await apply_migrations(database, create)
        await database.execute("INSERT INTO entries VALUES (1, 'Earthsea')")
        result = await apply_migrations(database, upgrade, previous=(create,))
        assert result == await replay(create, upgrade)
        assert not await sqlite_drift(database, result)
        assert await database.execute("SELECT label FROM entries", fetch=True) == [("Earthsea",)]

    with TemporaryDirectory() as directory:
        asyncio.run(run(Path(directory) / "entries.sqlite3"))




def cli_command(project, *arguments, code=0):
    """Run the public CLI from a disposable project."""
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "narabi", *arguments],
        cwd=project, env={**os.environ, "PYTHONPATH": str(root)},
        text=True, capture_output=True, timeout=15, check=False,
    )
    assert result.returncode == code, result.stdout + result.stderr
    return result.stdout + result.stderr


def cli_project():
    """Scaffold a project and inspect it through public commands."""
    with TemporaryDirectory() as directory:
        project = Path(directory)
        assert "configuration is ready" in cli_command(project, "init")
        assert "connection check passed" in cli_command(project, "doctor")
        assert "class Entry" in cli_command(project, "stubs", "models")
        assert cli_command(project, "privacy", "inventory") == ""
        assert "Configure tool.narabi.seed" in cli_command(project, "seed", code=1)


def cli_migration():
    """Generate, apply, inspect, and roll back a migration with the CLI."""
    with TemporaryDirectory() as directory:
        project = Path(directory)
        cli_command(project, "init")
        assert "CREATE TABLE" in cli_command(project, "diff")
        assert "000001_initial.py" in cli_command(project, "migration", "create", "initial")
        assert "Pending:" in cli_command(project, "migrate", "--dry-run")
        cli_command(project, "migrate")
        assert "000001_initial" in cli_command(project, "history")
        assert "matches applied migration history" in cli_command(project, "status")
        assert "Rollback complete." in cli_command(project, "rollback", "--allow-destructive")


def cli_schema():
    """Preview, create, and infer a schema from a configured SQLite database."""
    with TemporaryDirectory() as directory:
        project = Path(directory)
        cli_command(project, "init")
        assert "CREATE TABLE" in cli_command(project, "schema", "--from-models")
        cli_command(project, "schema", "load-models")
        cli_command(project, "schema", "infer", "--output", "adopted.py")
        assert "class Entry" in (project / "adopted.py").read_text()


def load_tests(loader, tests, pattern):
    workflows = (
        database_transactions,
        database_configuration,
        database_connections,
        model_declaration_and_persistence,
        relation_queries,
        sqlite_migration_edits,
        cli_project,
        cli_migration,
        cli_schema,
    )
    tests.addTests(unittest.FunctionTestCase(workflow) for workflow in workflows)
    return tests
