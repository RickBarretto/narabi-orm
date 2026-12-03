"""Execute recorded schema edits and historical data steps.

>>> from asyncio import run
>>> from narabi import Primary
>>> from types import ModuleType
>>> from . import migrate
>>> module = ModuleType("initial")
>>> @migrate
... async def initial(query):
...     async with query.create("notes") as notes:
...         notes.add("id", Primary[int])
>>> initial.__module__ = module.__name__
>>> module.initial = initial

>>> schema = run(apply_migrations(Database("sqlite", ":memory:"), module))
>>> schema.table("notes").name
'notes'
"""

from collections.abc import Iterable
from contextlib import asynccontextmanager
from types import ModuleType

from ..database import Database
from .errors import MigrationError
from .lookup import apply_lookup
from .planning import _DataStep as _DataStep
from .planning import _Edit as _Edit
from .planning import _prepare as _prepare
from .planning import _RecordingQuery as _RecordingQuery
from .planning import _validate_edits as _validate_edits
from .schema import Schema
from .sqlite import sqlite_drift
from .sqlite_edits import apply_sqlite_edit


def _require_backend(database):
    """Validate that an executor exists for the configured backend.

    >>> assert _require_backend(Database("sqlite", ":memory:")) is None
    """
    if database.backend not in ("sqlite", "postgresql"):
        raise MigrationError(f"Unsupported migration backend {database.backend!r}")


@asynccontextmanager
async def _migration_transaction(database):
    """Own the migration connection and serialize concurrent PostgreSQL migrations.

    >>> from asyncio import run
    >>> db = Database("sqlite", ":memory:")

    >>> async def probe():
    ...     async with _migration_transaction(db):
    ...         return await db.execute("SELECT 1", fetch=True)
    >>> run(probe())[0][0]
    1
    """
    _require_backend(database)
    async with database.transaction(_migration=True):
        if database.backend == "postgresql":
            await database.execute(
                "SELECT pg_advisory_xact_lock(hashtext(current_database()), "
                "hashtext(current_schema() || ':narabi:migrations'))",
                fetch=True,
            )
        yield


async def _drift(database, expected):
    """Compare the expected schema with the live catalog for the configured backend.

    >>> from asyncio import run
    >>> db = Database("sqlite", ":memory:")

    >>> bool(run(_drift(db, Schema())))
    False
    """
    if database.backend == "postgresql":
        from .postgresql import postgresql_drift

        return await postgresql_drift(database, expected)
    return await sqlite_drift(database, expected)


async def _run_data_step(database, step):
    """Run a historical data callback against the schema recorded for its step.

    >>> from asyncio import run
    >>> db = Database("sqlite", ":memory:")

    >>> async def verify(query):
    ...     return False
    >>> async def run_verification():
    ...     async with _migration_transaction(db):
    ...         await _run_data_step(db, _DataStep(verify, "verify", Schema(), "initial.verify"))
    >>> run(run_verification())
    Traceback (most recent call last):
    ...
    narabi.migrations.errors.MigrationError: initial.verify: migration verification failed
    While executing @verify step initial.verify
    """
    from .historical import HistoricalQuery

    query = HistoricalQuery(database, step.schema, readonly=step.kind == "verify")
    try:
        passed = await step.function(query)
        if step.kind == "verify" and passed is not True:
            raise MigrationError(f"{step.location}: migration verification failed")
    except Exception as error:
        error.add_note(f"While executing @{step.kind} step {step.location}")
        raise
    finally:
        query.close()


async def _execute(database, existing, desired, actions, *, before_edit=None):
    """Apply a checked batch and verify the resulting database schema.

    >>> from asyncio import run
    >>> db = Database("sqlite", ":memory:")

    >>> async def execute_empty_plan():
    ...     async with _migration_transaction(db):
    ...         return await _execute(db, Schema(), Schema(), [])
    >>> assert run(execute_empty_plan()) is None
    """
    backend = "PostgreSQL" if database.backend == "postgresql" else "SQLite"
    if await _drift(database, existing):
        raise MigrationError(f"Live {backend} schema differs from the supplied migration history")
    deferred = []
    if database.backend == "postgresql":
        from .postgres_executor import apply_postgresql_edit, finish_postgresql_edits
    for action in actions:
        if isinstance(action, _DataStep):
            await _run_data_step(database, action)
            continue
        if before_edit is not None:
            await before_edit(action)
        if database.backend == "postgresql":
            await apply_postgresql_edit(database, action, deferred=deferred)
        else:
            await apply_sqlite_edit(database, action)
        await apply_lookup(database, action.before, action.after)
    if database.backend == "postgresql":
        await finish_postgresql_edits(database, deferred)
    elif await database.execute("PRAGMA foreign_key_check", fetch=True):
        raise MigrationError("Migration would leave broken SQLite foreign keys")
    if await _drift(database, desired):
        raise MigrationError(f"{backend} migration did not produce the replayed schema")


async def apply_migrations(
    database: Database, *modules: ModuleType,
    previous: Iterable[ModuleType] = (), allow_destructive: bool = False,
) -> Schema:
    """Apply migration modules with caller-supplied history.

    >>> from asyncio import run
    >>> from narabi import Primary
    >>> from types import ModuleType
    >>> from . import migrate
    >>> module = ModuleType("initial")
    >>> @migrate
    ... async def initial(query):
    ...     async with query.create("notes") as notes:
    ...         notes.add("id", Primary[int])
    >>> initial.__module__ = module.__name__
    >>> module.initial = initial

    >>> schema = run(apply_migrations(Database("sqlite", ":memory:"), module))
    >>> schema.table("notes").columns[0].primary
    True
    """
    _require_backend(database)
    plan = await _prepare(modules, previous, allow_destructive=allow_destructive)
    async with _migration_transaction(database):
        await _execute(database, *plan)
    return plan[1]
