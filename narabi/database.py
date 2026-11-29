from asyncio import Lock, Task, current_task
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


@dataclass
class _Transaction:
    database: "Database"
    connection: Any
    owner: Task | None
    undo: list[Callable[[], None]] = field(default_factory=list)
    completion: dict[object, tuple[_Callback | None, _Callback | None]] = field(default_factory=dict)
    rollback_only: bool = False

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


@asynccontextmanager
async def _sqlite_connection(target, *, migration):
    driver = _load_driver("aiosqlite", "sqlite")
    async with driver.connect(target) as connection:
        foreign_keys = "OFF" if migration else "ON"
        async with connection.execute(f"PRAGMA foreign_keys = {foreign_keys}"):
            pass
        async with connection.execute("BEGIN IMMEDIATE" if migration else "BEGIN"):
            pass
        yield connection


@asynccontextmanager
async def _postgresql_connection(target, *, migration):
    driver = _load_driver("psycopg", "postgres")
    async with await driver.AsyncConnection.connect(target) as connection:
        yield connection


_CONNECTIONS = {"sqlite": _sqlite_connection, "postgresql": _postgresql_connection}


class Database:
    def __init__(self, backend, database, *, pool=False):
        if type(pool) is not bool or (pool and backend != "postgresql"):
            raise ValueError("pool must be a boolean and requires PostgreSQL when enabled")
        if backend not in _CONNECTIONS:
            raise ValueError(f"Unsupported backend: {backend}")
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

        project = Project.load(path)
        backend, target = project.database_settings(profile)
        return cls(backend, target, pool=project.database_config(profile).get("pool", False))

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
    async def _connect(self, *, migration=False):
        if self._pool_enabled:
            if self._pool is None:
                raise RuntimeError("Open the PostgreSQL pool before using the database")
            manager = self._pool.connection()
        else:
            manager = _CONNECTIONS[self.backend](self.database, migration=migration)
        async with manager as connection:
            yield connection

    @asynccontextmanager
    async def transaction(self, *, _migration=False):
        if self._sandbox_owner is not None and self._sandbox_owner is not current_task():
            raise RuntimeError("Run sandbox database operations in the console task")
        parent = _owned_transaction(self._active)
        if parent is not None:
            if _migration:
                raise RuntimeError("Migration transactions must be outermost")
            async with self._savepoint(parent):
                yield self
            return
        transaction = None
        committed = False
        try:
            connection_context = self._connect(migration=True) if _migration else self._connect()
            async with connection_context as connection:
                transaction = _Transaction(self, connection, current_task())
                token = self._active.set(transaction)
                contextual_token = _contextual_transaction.set(transaction)
                try:
                    yield self
                    if transaction.rollback_only:
                        raise RuntimeError("Transaction cannot commit after a savepoint failure")
                    await connection.commit()
                    committed = True
                except BaseException:
                    try:
                        await connection.rollback()
                    finally:
                        for restore in reversed(transaction.undo):
                            restore()
                    raise
                finally:
                    _contextual_transaction.reset(contextual_token)
                    self._active.reset(token)
        except BaseException as failure:
            if transaction is not None:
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
        try:
            await self.execute(f"SAVEPOINT {name}")
        except BaseException:
            parent.rollback_only = True
            raise
        token = self._active.set(child)
        contextual_token = _contextual_transaction.set(child)
        try:
            try:
                yield
                if child.rollback_only:
                    raise RuntimeError("Transaction cannot commit after a savepoint failure")
                await self.execute(f"RELEASE SAVEPOINT {name}")
            finally:
                _contextual_transaction.reset(contextual_token)
                self._active.reset(token)
        except BaseException as failure:
            try:
                await self.execute(f"ROLLBACK TO SAVEPOINT {name}")
                await self.execute(f"RELEASE SAVEPOINT {name}")
            except BaseException as cleanup_error:
                parent.rollback_only = True
                failure.add_note(f"Savepoint cleanup failed: {cleanup_error!r}")
            for restore in reversed(child.undo):
                restore()
            try:
                await child.finish(committed=False)
            except Exception as callback_error:
                failure.add_note(f"Transaction completion hook failed: {callback_error!r}")
            raise
        else:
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
        async with transaction.connection.cursor() as cursor:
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
