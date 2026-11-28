from contextlib import asynccontextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import tomllib


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


class Database:
    def __init__(self, backend, database):
        if backend not in {"sqlite", "postgresql"}:
            raise ValueError(f"Unsupported backend: {backend}")
        self.backend = backend
        self.database = database
        self.placeholder = "?" if backend == "sqlite" else "%s"
        self._active = ContextVar("record_connection", default=None)

    @classmethod
    def from_config(cls, path="records.toml", *, profile=None):
        path = Path(path).resolve()
        profile = profile or os.getenv("RECORDS_ENV", "dev")
        settings = tomllib.loads(path.read_text(encoding="utf-8"))[profile]
        backend = settings.get("backend", "sqlite")
        target = (
            os.environ[settings["database_env"]]
            if "database_env" in settings
            else settings["database"]
        )
        if backend == "sqlite":
            target = path.parent / target
        return cls(backend, target)

    @asynccontextmanager
    async def _connect(self):
        if self.backend == "sqlite":
            import aiosqlite

            async with aiosqlite.connect(self.database) as connection:
                async with connection.execute("PRAGMA foreign_keys = ON"):
                    pass
                async with connection.execute("BEGIN"):
                    pass
                yield connection
        else:
            import psycopg

            async with await psycopg.AsyncConnection.connect(self.database) as connection:
                yield connection

    @asynccontextmanager
    async def transaction(self):
        if self._active.get() is not None:
            raise RuntimeError("Nested transactions are unsupported")
        async with self._connect() as connection:
            undo = []
            token = self._active.set((connection, undo))
            try:
                yield self
                await connection.commit()
            except BaseException:
                try:
                    await connection.rollback()
                finally:
                    for restore in reversed(undo):
                        restore()
                raise
            finally:
                self._active.reset(token)

    def _on_rollback(self, restore):
        transaction = self._active.get()
        if transaction is not None:
            transaction[1].append(restore)

    async def execute(self, sql, params=(), *, fetch=False):
        """Execute SQL with native placeholders and optionally return rows."""
        transaction = self._active.get()
        if transaction is None:
            async with self.transaction():
                return await self.execute(sql, params, fetch=fetch)
        connection, _ = transaction
        async with connection.cursor() as cursor:
            if params:
                await cursor.execute(sql, params)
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
    if _default is not None:
        return _default
    key = (Path.cwd(), os.getenv("RECORDS_ENV", "dev"))
    if key not in _configured:
        _configured[key] = Database.from_config(profile=key[1])
    return _configured[key]
