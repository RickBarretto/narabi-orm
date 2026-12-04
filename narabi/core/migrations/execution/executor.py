"""Execute recorded schema edits and historical data steps.

>>> from asyncio import run
>>> from narabi import Primary
>>> from types import ModuleType
>>> from .. import migrate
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

from ...database import Database
from ..errors import MigrationError
from ..lookup import apply_lookup
from ..planning import _DataStep as _DataStep
from ..planning import _Edit as _Edit
from ..planning import _prepare as _prepare
from ..planning import _RecordingQuery as _RecordingQuery
from ..planning import _validate_edits as _validate_edits
from ..schema import Schema


def _require_backend(database):
    """Validate that an executor exists for the configured backend.

    >>> assert _require_backend(Database("sqlite", ":memory:")) is None
    """
    if getattr(database, "_driver", None) is None:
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
        await database._driver.lock_migrations(database)
        yield


async def _drift(database, expected):
    """Compare the expected schema with the live catalog for the configured backend.

    >>> from asyncio import run
    >>> db = Database("sqlite", ":memory:")

    >>> bool(run(_drift(db, Schema())))
    False
    """
    return await database._driver.drift(database, expected)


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
    narabi.core.migrations.errors.MigrationError: initial.verify: migration verification failed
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
    """Apply planned edits and data steps in order inside the caller’s transaction.

    Check drift before applying edits. Finish driver work such as deferred
    constraints before checking the final schema.

    >>> from asyncio import run
    >>> db = Database("sqlite", ":memory:")

    >>> async def execute_empty_plan():
    ...     async with _migration_transaction(db):
    ...         return await _execute(db, Schema(), Schema(), [])
    >>> assert run(execute_empty_plan()) is None
    """
    backend = database._driver.label
    if await _drift(database, existing):
        raise MigrationError(f"Live {backend} schema differs from the supplied migration history")
    async with database._driver.migration_edits(database) as apply:
        await _apply_actions(database, apply, actions, before_edit)
    if await _drift(database, desired):
        raise MigrationError(f"{backend} migration did not produce the replayed schema")


async def _apply_actions(database, apply, actions, before_edit):
    """Run structural edits and data steps in their declared order.

    >>> from asyncio import run
    >>> from unittest.mock import AsyncMock
    >>> apply = AsyncMock()
    >>> run(_apply_actions(None, apply, (), None))
    >>> apply.await_count
    0
    """
    for action in actions:
        if isinstance(action, _DataStep):
            await _run_data_step(database, action)
            continue
        if before_edit is not None:
            await before_edit(action)
        await apply(action)
        await apply_lookup(database, action.before, action.after)


async def apply_migrations(
    database: Database, *modules: ModuleType,
    previous: Iterable[ModuleType] = (), allow_destructive: bool = False,
) -> Schema:
    """Apply migration modules with caller-supplied history.

    >>> from asyncio import run
    >>> from narabi import Primary
    >>> from types import ModuleType
    >>> from .. import migrate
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
