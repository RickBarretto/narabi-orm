"""Insert and update individual rows and track their saved snapshots."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from ..database import identifier
from .bulk import physical_values
from .lifecycle import assign_fields
from .optimistic import VERSION, StaleRecordError, version_column, write_target
from .soft_delete import DELETED_AT
from .state import PersistenceState, restore_on_rollback

if TYPE_CHECKING:
    from ..database import Database


@dataclass(frozen=True)
class _RowWrite:
    """Carry the record and values needed for a write.

    Examples
    --------

        >>> _RowWrite(object, object(), None, {"id": 3}, None, None).values
        {'id': 3}
    """
    model: Any
    instance: Any
    state: PersistenceState | None
    values: dict[str, object]
    database: Database
    clock: Callable[[], datetime]


async def write_row(request: _RowWrite) -> None:
    """Write a row and synchronize the instance with the new saved snapshot.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table(name="books")
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> from asyncio import run
        >>> from narabi import Database
        >>> async def example():
        ...     db = Database("sqlite", ":memory:")
        ...     async with db.transaction():
        ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT)")
        ...         book = await Book.create(id=1, name="Earthsea", db=db)
        ...         book.name = "Tehanu"
        ...         assert book.changed
        ...         await book.save()
        ...         assert not book.changed and (await Book.find(1, db=db)).name == "Tehanu"
        >>> run(example())
    """
    model, instance, state, values, database, clock = (
        request.model, request.instance, request.state, request.values, request.database, request.clock,
    )
    key = model._record_key
    current_key = values[key]
    previous_managed = {name: getattr(instance, name) for name in model._record_managed_fields}
    preserved = _prepare_managed_values(model, state, values, clock)
    original = deepcopy(values)
    original.update(preserved)

    if state is None:
        row = await _insert_row(model, values, database)
        restore_on_rollback(instance, database, state, (key, getattr(instance, key)), previous_managed)
        assign_fields(instance, {key: row[0]})
        if model._record_optimistic_lock:
            values[VERSION] = original[VERSION] = row[1]
    else:
        if current_key != state.key:
            raise ValueError("The ID of a saved record cannot change")
        del values[key]
        version = await _update_row(model, state, values, database)
        if model._record_optimistic_lock:
            values[VERSION] = original[VERSION] = version
        restore_on_rollback(instance, database, state, (key, getattr(instance, key)), previous_managed)

    values.pop(key, None)
    assign_fields(instance, values)
    assign_fields(instance, preserved)
    saved_key = getattr(instance, key)
    original[key] = saved_key
    instance._record_state = PersistenceState(database, saved_key, original)


def _prepare_managed_values(model: Any, state: PersistenceState | None, values: dict[str, object], clock: Callable[[], datetime]) -> dict[str, object]:
    """Set write timestamps and collect managed values an update preserves.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table.timestamps(name="books")
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> from asyncio import run
        >>> from narabi import Database
        >>> async def example():
        ...     db = Database("sqlite", ":memory:")
        ...     async with db.transaction():
        ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT, created_at TEXT, updated_at TEXT)")
        ...         book = await Book.create(id=1, name="Earthsea", db=db)
        ...         created = book.created_at
        ...         assert created == book.updated_at
        ...         await book.update(name="Tehanu")
        ...         assert book.created_at == created
        >>> run(example())
    """
    _set_write_timestamps(model, state, values, clock)
    if state is None:
        if model._record_soft_delete:
            values[DELETED_AT] = None
        return {}
    return _preserved_managed_values(model, state)


def _set_write_timestamps(model: Any, state: PersistenceState | None, values: dict[str, object], clock: Callable[[], datetime]) -> None:
    """Set managed timestamps for an insert or update.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> values = {}
        >>> _set_write_timestamps(SimpleNamespace(_record_managed_fields=("updated_at",)), None, values, lambda: "now")
        >>> values
        {'created_at': 'now', 'updated_at': 'now'}
    """
    if "updated_at" not in model._record_managed_fields:
        return
    now = clock()
    if state is None:
        values["created_at"] = now
    values["updated_at"] = now


def _preserved_managed_values(model: Any, state: PersistenceState) -> dict[str, object]:
    """Collect saved values that updates must preserve.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> model = SimpleNamespace(_record_managed_fields=("updated_at",), _record_soft_delete=False)
        >>> _preserved_managed_values(model, SimpleNamespace(original={"created_at": "then"}))
        {'created_at': 'then'}
    """
    timestamps = "updated_at" in model._record_managed_fields
    preserved = {}
    if timestamps:
        preserved["created_at"] = state.original["created_at"]
    if model._record_soft_delete:
        preserved[DELETED_AT] = state.original[DELETED_AT]
    return preserved


async def _insert_row(model: Any, values: dict[str, object], database: Database) -> Sequence[object]:
    """Insert a row and return its generated key and any lock version.

    Examples
    --------

        >>> from narabi import Increment
        >>> from narabi import Primary, table
        >>> @table(name="books")
        ... class Book:
        ...     id: Primary[int] = Increment()
        ...     name: str
        >>> from asyncio import run
        >>> from narabi import Database
        >>> async def example():
        ...     db = Database("sqlite", ":memory:")
        ...     async with db.transaction():
        ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT)")
        ...         book = await Book.create(name="Earthsea", db=db)
        ...         assert book.id == 1
        >>> run(example())
    """
    key = model._record_key
    if model._record_automatic_key is not None and values[key] is None:
        del values[key]
    bound = physical_values(model, values, database)
    if bound:
        insert_columns = ", ".join(identifier(model._record_columns[name]) for name in bound)
        markers = ", ".join([database.placeholder] * len(bound))
        insert = f"({insert_columns}) VALUES ({markers})"
    else:
        insert = "DEFAULT VALUES"
    returning = identifier(model._record_columns[key])
    if (version := version_column(model)) is not None:
        returning += f", {version}"
    rows = await database.execute(
        f"INSERT INTO {model._record_table} {insert} RETURNING {returning}",
        tuple(bound.values()), fetch=True,
    )
    return rows[0]


async def _update_row(model: Any, state: PersistenceState, values: Mapping[str, object], database: Database) -> int | None:
    """Write changed columns or check for the current row on a no-op save.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table(name="books")
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> from asyncio import run
        >>> from narabi import Database
        >>> async def example():
        ...     db = Database("sqlite", ":memory:")
        ...     async with db.transaction():
        ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT)")
        ...         book = await Book.create(id=1, name="Earthsea", db=db)
        ...         await book.save()
        ...         assert not book.changed
        ...         await book.update(name="Tehanu")
        ...         assert (await Book.find(1, db=db)).name == "Tehanu"
        >>> run(example())
    """
    managed_fields = model._record_managed_fields
    updates = _changed_values(values, state, managed_fields)
    condition, target = write_target(model, state, database)
    version = version_column(model)
    affected = await _write_updates(model, updates, database, (condition, target), version)
    if not affected:
        if version is not None:
            raise StaleRecordError(model)
        raise LookupError("The saved record no longer exists")
    if version is not None:
        return cast(Sequence[Sequence[int]], affected)[0][0] if updates else cast(int, state.original[VERSION])
    return None


def _changed_values(values: Mapping[str, object], state: PersistenceState, managed_fields: Collection[str]) -> dict[str, object]:
    """Return user edits and any managed update timestamp.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> state = SimpleNamespace(original={"id": 1, "name": "Old"})
        >>> _changed_values({"id": 1, "name": "New"}, state, ())
        {'name': 'New'}
    """
    return {
        name: value for name, value in values.items()
        if name == "updated_at" and "updated_at" in managed_fields
        or (name not in managed_fields and value != state.original[name])
    }


async def _write_updates(model: Any, updates: Mapping[str, object], database: Database, match: tuple[str, tuple[object, ...]], version: str | None) -> int | Sequence[Sequence[int]]:
    """Write changed columns or check that the saved row still exists.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> database = SimpleNamespace(execute=AsyncMock(return_value=[(1,)]))
        >>> run(_write_updates(SimpleNamespace(_record_table="books"), {}, database, ("id = ?", (1,)), None))
        [(1,)]
    """
    condition, target = match
    if updates:
        bound = physical_values(model, updates, database)
        assignments = ", ".join(
            f"{identifier(model._record_columns[name])} = {database.placeholder}" for name in bound
        )
        returning = ""
        if version is not None:
            assignments += f", {version} = {version} + 1"
            returning = f" RETURNING {version}"
        affected = await database.execute(
            f"UPDATE {model._record_table} SET {assignments} WHERE {condition}{returning}",
            (*bound.values(), *target), fetch=version is not None,
        )
    else:
        affected = await database.execute(
            f"SELECT 1 FROM {model._record_table} WHERE {condition}", target, fetch=True,
        )
    return affected
