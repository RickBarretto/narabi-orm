from asyncio import CancelledError, Lock, Task, current_task, ensure_future, shield
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib import import_module
import os
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import uuid4


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


_Callback = Callable[[], Awaitable[None]]


class _DriverOperation:
    """Wait for a driver operation even when its caller is cancelled."""

    cancelled: CancelledError | None = None

    async def wait(self, awaitable):
        operation = ensure_future(awaitable)
        while not operation.done():
            try:
                await shield(operation)
            except CancelledError as error:
                if not operation.cancelled():
                    self.cancelled = error
            except Exception:
                break
        return operation.result()

    def check(self):
        if self.cancelled is not None:
            raise self.cancelled


@dataclass
class _Transaction:
    database: "Database"
    connection: Any
    owner: Task | None
    undo: list[Callable[[], None]] = field(default_factory=list)
    completion: dict[object, tuple[_Callback | None, _Callback | None]] = field(default_factory=dict)
    rollback_only: bool = False
    enum_lookups: dict = field(default_factory=dict)

    async def finish(self, *, committed):
        errors = []
        for commit, rollback in self.completion.values():
            callback = commit if committed else rollback
            if callback is not None:
                try:
                    await callback()
                except Exception as error:
                    errors.append(error)
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise ExceptionGroup("Transaction completion hooks failed", errors)


_contextual_transaction = ContextVar("record_transaction", default=None)


def _owned_transaction(context):
    transaction = context.get()
    if transaction is None:
        return None
    try:
        owner = current_task()
    except RuntimeError:
        return None
    if transaction.owner is owner:
        return transaction
    return None


class _SQLParameters(tuple):
    def __repr__(self):
        return "<redacted SQL parameters>"


class _NamedSQLParameters(dict):
    def __repr__(self):
        return "<redacted SQL parameters>"


class MissingDriverError(RuntimeError):
    """A configured database driver is missing from the installation."""


def _load_driver(module, extra):
    try:
        return import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module:
            raise
        raise MissingDriverError(f"Install narabi-orm[{extra}] to use {module}") from error


class SQLiteWALRuntimeError(ValueError):
    """The runtime does not meet Narabi's WAL version requirement."""


def _sqlite_wal_fixed(version):
    return (
        version >= (3, 51, 3)
        or (version[:2] == (3, 44) and version[2] >= 6)
        or (version[:2] == (3, 50) and version[2] >= 7)
    )


async def _sqlite_scalar(connection, sql):
    async with connection.execute(sql) as cursor:
        return (await cursor.fetchone())[0]


@asynccontextmanager
async def _sqlite_connection(target, *, migration=False, write=False, settings=None, inspect=False):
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
    driver = _load_driver("psycopg", "postgres")
    connection = await driver.AsyncConnection.connect(target)
    try:
        yield connection
    finally:
        await connection.close()


class Database:
    def __init__(self, backend, database, *, pool=False, journal_mode=None,
                 synchronous=None, busy_timeout_ms=None):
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
        from .project import Project

        return Project.load(path).database(profile=profile, allow_pool=True, database_class=cls)

    async def _sqlite_diagnostics(self, *, missing):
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
        """Start the configured PostgreSQL pool and wait for a connection."""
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
        """Close the PostgreSQL pool during application shutdown."""
        if self._pool_lock is None:
            return
        async with self._pool_lock:
            pool, self._pool = self._pool, None
            if pool is not None:
                await pool.close()

    @asynccontextmanager
    async def _connect(self, *, migration=False, write=False):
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

    @asynccontextmanager
    async def _checkout(self, manager):
        operation = _DriverOperation()
        connection = await operation.wait(manager.__aenter__())
        try:
            operation.check()
            yield connection
        finally:
            await operation.wait(manager.__aexit__(None, None, None))
        operation.check()

    @asynccontextmanager
    async def transaction(self, *, write=False, _migration=False):
        """Start a transaction, optionally acquiring SQLite's writer lock up front."""
        if type(write) is not bool or (write and self.backend != "sqlite"):
            raise ValueError("write must be a boolean and requires SQLite when enabled")
        if self._sandbox_owner is not None and self._sandbox_owner is not current_task():
            raise RuntimeError("Run sandbox database operations in the console task")
        parent = _owned_transaction(self._active)
        if parent is not None:
            if _migration:
                raise RuntimeError("Migration transactions must be outermost")
            if write:
                raise ValueError("Write intent must be declared on the outermost transaction")
            async with self._savepoint(parent):
                yield self
            return
        transaction = None
        committed = None
        try:
            if _migration:
                connection_context = self._connect(migration=True)
            elif write:
                connection_context = self._connect(write=True)
            else:
                connection_context = self._connect()
            async with self._checkout(connection_context) as connection:
                transaction = _Transaction(self, connection, current_task())
                token = self._active.set(transaction)
                contextual_token = _contextual_transaction.set(transaction)
                operation = _DriverOperation()
                committing = False
                try:
                    yield self
                    if transaction.rollback_only:
                        raise RuntimeError("Transaction is marked rollback-only")
                    committing = True
                    await operation.wait(connection.commit())
                    committed = True
                except BaseException as failure:
                    unknown = committing and self.backend == "postgresql" and connection.closed
                    if unknown:
                        failure.add_note("The database commit outcome is unknown")
                    else:
                        try:
                            await operation.wait(connection.rollback())
                        except BaseException as cleanup_error:
                            failure.add_note(f"Transaction rollback failed: {cleanup_error!r}")
                            try:
                                await operation.wait(connection.close())
                            except BaseException as close_error:
                                failure.add_note(f"Connection close failed: {close_error!r}")
                                raise failure from close_error
                        committed = False
                        for restore in reversed(transaction.undo):
                            restore()
                        operation.check()
                    raise
                finally:
                    _contextual_transaction.reset(contextual_token)
                    self._active.reset(token)
                operation.check()
        except BaseException as failure:
            if committed is not None:
                try:
                    await transaction.finish(committed=committed)
                except Exception as callback_error:
                    failure.add_note(f"Transaction completion hook failed: {callback_error!r}")
            raise
        else:
            await transaction.finish(committed=True)

    @asynccontextmanager
    async def _savepoint(self, parent):
        name = f"narabi_{uuid4().hex}"
        child = _Transaction(self, parent.connection, parent.owner)
        operation = _DriverOperation()
        try:
            await operation.wait(self._execute(parent.connection, f"SAVEPOINT {name}"))
        except BaseException:
            parent.rollback_only = True
            raise
        token = self._active.set(child)
        contextual_token = _contextual_transaction.set(child)
        try:
            try:
                operation.check()
                yield
                if child.rollback_only:
                    raise RuntimeError("Transaction is marked rollback-only")
                await operation.wait(self._execute(parent.connection, f"RELEASE SAVEPOINT {name}"))
            finally:
                _contextual_transaction.reset(contextual_token)
                self._active.reset(token)
        except BaseException as failure:
            try:
                await operation.wait(self._execute(parent.connection, f"ROLLBACK TO SAVEPOINT {name}"))
                await operation.wait(self._execute(parent.connection, f"RELEASE SAVEPOINT {name}"))
            except BaseException as cleanup_error:
                parent.rollback_only = True
                failure.add_note(f"Savepoint cleanup failed: {cleanup_error!r}")
                self._merge_savepoint(parent, child)
                raise failure from cleanup_error
            for restore in reversed(child.undo):
                restore()
            try:
                await child.finish(committed=False)
            except Exception as callback_error:
                failure.add_note(f"Transaction completion hook failed: {callback_error!r}")
            operation.check()
            raise
        else:
            self._merge_savepoint(parent, child)
            if operation.cancelled is not None:
                parent.rollback_only = True
                operation.check()

    @staticmethod
    def _merge_savepoint(parent, child):
        parent.undo.extend(child.undo)
        for key, callbacks in child.completion.items():
            parent.completion.setdefault(key, callbacks)

    @asynccontextmanager
    async def _operation(self):
        if _owned_transaction(self._active) is not None:
            yield
        else:
            async with self.transaction():
                yield

    def _on_completion(self, key, *, commit=None, rollback=None):
        transaction = _owned_transaction(self._active)
        if transaction is None:
            raise RuntimeError("Completion hooks require an active transaction")
        transaction.completion.setdefault(key, (commit, rollback))

    def _on_rollback(self, restore):
        transaction = _owned_transaction(self._active)
        if transaction is not None:
            transaction.undo.append(restore)

    async def execute(self, sql, params=(), *, fetch=False):
        """Execute SQL with native placeholders and optionally return rows."""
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

    @staticmethod
    async def _execute(connection, sql, params=(), *, fetch=False):
        async with connection.cursor() as cursor:
            if params:
                binding = _NamedSQLParameters(params) if isinstance(params, dict) else _SQLParameters(params)
                await cursor.execute(sql, binding)
            else:
                await cursor.execute(sql)
            if fetch:
                return await cursor.fetchall()
            return cursor.rowcount


_default = None
_configured = {}


def use_database(database):
    global _default
    _default = database


def default_database():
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
    if state is None:
        return requested if requested is not None else default_database()
    if requested is not None and requested is not state.database:
        raise ValueError("Record belongs to another database")
    return state.database
