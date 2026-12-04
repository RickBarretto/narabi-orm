"""Coordinate validation, lifecycle hooks, and table writes.

Coordinate the steps of a model write so validation and hooks see a
consistent record. Row writes update the saved snapshot. Transaction
completion determines when commit and rollback hooks run.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import AbstractAsyncContextManager, nullcontext
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol, cast

from ..database import database_for
from .bulk import bulk_write, upsert_columns
from .lifecycle import assign_fields
from .optimistic import VERSION, StaleRecordError, write_target
from .row_writes import _RowWrite, write_row
from .soft_delete import WithDeleted, set_deleted
from .state import restore_on_rollback
from .validation import ValidationError

if TYPE_CHECKING:
    from ..database import Database
    from .state import PersistenceState
from .lifecycle import Lifecycle
from .validation import PrepareRecord

type _WriteOperation = Callable[[Database], AbstractAsyncContextManager[object]]


class _ValidateValues(Protocol):
    def __call__(self, instance: object, *, prepared: Mapping[str, object] | None = None) -> Awaitable[dict[str, object]]: ...



def configure_writes(cls: Any, prepare: PrepareRecord, aliases: Mapping[str, str], hooks: Lifecycle, *, clock: Callable[[], datetime]) -> None:
    """Attach validated persistence operations to the declared table class.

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
        ...         assert book.persisted
        ...         assert (await Book.find(1, db=db)).name == "Earthsea"
        >>> run(example())
    """
    needs_transaction = cls._record_optimistic_lock or hooks.has_persistence_hooks

    def write_operation(database: Database) -> AbstractAsyncContextManager[object]:
        """Wrap operations that need a transaction boundary.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table(name="books", optimistic_lock=True)
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> from asyncio import run
            >>> from narabi import Database
            >>> async def example():
            ...     db = Database("sqlite", ":memory:")
            ...     async with db.transaction():
            ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT, version INTEGER NOT NULL DEFAULT 1)")
            ...         book = await Book.create(id=1, name="Earthsea", db=db)
            ...         assert book.version == 1
            ...         await book.update(name="Tehanu")
            ...         assert book.version == 2
            >>> run(example())
        """
        return database._operation() if needs_transaction else nullcontext()

    async def validated_values(instance: object, *, prepared: Mapping[str, object] | None=None) -> dict[str, object]:
        """Prepare validated storage values or raise the model validation error.

        Examples
        --------

            >>> from narabi import Length, Primary, table
            >>> @table(name="books")
            ... class Book:
            ...     id: Primary[int]
            ...     name: Length[str, 2, 40]
            >>> from asyncio import run
            >>> from narabi import Database
            >>> async def example():
            ...     db = Database("sqlite", ":memory:")
            ...     async with db.transaction():
            ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT)")
            ...         try:
            ...             await Book.create(id=1, name="X", db=db)
            ...         except ValidationError:
            ...             assert await Book.find(1, db=db) is None
            ...         else:
            ...             raise AssertionError("Expected validation to reject the name")
            >>> run(example())
        """
        values, result = await prepare(instance, prepared=prepared)
        if not result.valid:
            raise ValidationError(result.errors)
        return values

    _configure_creation(cls, validated_values)
    save_operations = _SaveOperations(cls, validated_values, aliases, hooks, write_operation, clock)
    _configure_save(save_operations)
    _configure_deletion(cls, hooks, write_operation)


def _configure_creation(cls: Any, validated_values: _ValidateValues) -> None:
    """Attach individual creation and bulk writes.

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
        ...         assert await Book.bulk_insert([{"id": 1, "name": "Earthsea"}], db=db) == 1
        ...         assert (await Book.find(1, db=db)).name == "Earthsea"
        >>> run(example())
    """

    @classmethod
    async def create(cls, *, db: Database | None=None, **values: object) -> Any:
        """Construct and save a new row.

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
            ...         assert book.persisted
            ...         assert (await Book.find(1, db=db)).name == "Earthsea"
            >>> run(example())
        """
        instance = cls(**values)
        await instance.save(db=db)
        return instance

    @classmethod
    async def bulk_insert(cls, rows: Iterable[Mapping[str, object]], *, db: Database | None=None) -> int:
        """Insert validated constructor mappings and return the number of rows written.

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
            ...         assert await Book.bulk_insert([{"id": 1, "name": "Earthsea"}], db=db) == 1
            ...         assert (await Book.find(1, db=db)).name == "Earthsea"
            >>> run(example())
        """
        return await bulk_write(cls, rows, validated_values, db=db)

    @classmethod
    async def bulk_upsert(cls, rows: Iterable[Mapping[str, object]], *, conflict: str | Iterable[str], update: str | Iterable[str], db: Database | None=None) -> int:
        """Insert rows or update the specified fields when the conflict key matches.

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
            ...         count = await Book.bulk_upsert(
            ...             [{"id": 1, "name": "Tehanu"}], conflict="id", update="name", db=db,
            ...         )
            ...         assert count == 1 and (await Book.find(1, db=db)).name == "Tehanu"
            >>> run(example())
        """
        upsert = upsert_columns(cls, conflict, update)
        return await bulk_write(cls, rows, validated_values, db=db, upsert=upsert)

    cls.create = create
    cls.bulk_insert = bulk_insert
    cls.bulk_upsert = bulk_upsert


@dataclass(frozen=True)
class _SaveOperations:
    """Carry the hooks and settings used to save a model.

    Examples
    --------

        >>> _SaveOperations(object, None, {}, None, None, None).aliases
        {}
    """
    model: Any
    validated_values: _ValidateValues
    aliases: Mapping[str, str]
    hooks: Lifecycle
    write_operation: _WriteOperation
    clock: Callable[[], datetime]


def _configure_save(operations: _SaveOperations) -> None:
    """Attach validated updates and saves that dispatch lifecycle hooks.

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
        ...         assert await book.update(name="Tehanu") is book
        ...         assert (await Book.find(1, db=db)).name == "Tehanu"
        >>> run(example())
    """

    async def update[T](self: T, *, db: Database | None=None, **values: object) -> T:
        """Assign constructor fields, save the record, and return it.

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
            ...         assert await book.update(name="Tehanu") is book
            ...         assert (await Book.find(1, db=db)).name == "Tehanu"
            >>> run(example())
        """
        return await _update_record(self, operations, values, db)

    async def save(self, *, db: Database | None=None) -> None:
        """Validate and persist field values with lifecycle notifications.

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
            ...         book = Book(id=1, name="Earthsea")
            ...         await book.save(db=db)
            ...         assert book.persisted and not book.changed
            >>> run(example())
        """
        await _save_record(self, operations, db)

    operations.model.save = save
    operations.model.update = update


async def _save_record(instance: Any, operations: _SaveOperations, db: Database | None) -> None:
    """Validate and write a record within its database operation.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock, MagicMock, patch
        >>> operation = MagicMock()
        >>> operation.validated_values = AsyncMock(return_value={})
        >>> operation.hooks.has.return_value = False
        >>> operation.hooks.has_persistence_hooks = False
        >>> with patch(__name__ + ".write_row", new_callable=AsyncMock) as write:
        ...     run(_save_record(object(), operation, object()))
        ...     assert write.await_args.args[0].values == {}
        ...
    """
    state = getattr(instance, "_record_state", None)
    values = await operations.validated_values(instance)
    database = database_for(state, db)
    event = "create" if state is None else "update"
    async with operations.write_operation(database):
        if operations.hooks.has("before", "save", event):
            prepared = deepcopy(values)
            assign_fields(instance, values)
            await operations.hooks.run(instance, "before", "save", event)
            values = await operations.validated_values(instance, prepared=prepared)
        await write_row(_RowWrite(operations.model, instance, state, values, database, operations.clock))
        if operations.hooks.has_persistence_hooks:
            operations.hooks.schedule_completion(database, instance)
            await operations.hooks.run(instance, "after", event, "save")


async def _update_record[T](instance: T, operations: _SaveOperations, values: Mapping[str, object], db: Database | None) -> T:
    """Assign known attributes and save the record.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> record = SimpleNamespace(save=AsyncMock())
        >>> _ = run(_update_record(record, SimpleNamespace(aliases={"name"}), {"name": "Ada"}, None))
        >>> record.name
        'Ada'
    """
    for name in values:
        if name not in operations.aliases:
            raise ValueError(f"Unknown field: {name}")
    for name, value in values.items():
        setattr(instance, name, value)
    await cast(Any, instance).save(db=db)
    return instance


def _configure_deletion(cls: Any, hooks: Lifecycle, write_operation: _WriteOperation) -> None:
    """Attach deletion, and restoration when logical deletion is enabled.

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
        ...         assert await book.delete()
        ...         assert not book.persisted and await Book.find(1, db=db) is None
        >>> run(example())
    """
    operations = _DeletionOperations(cls, hooks, write_operation, cls._record_soft_delete)

    async def remove(self, db: Database | None, *, hard: bool) -> bool:
        """Delete a row and dispatch deletion hooks.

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
            ...         assert await book.delete()
            ...         assert not book.persisted and await Book.find(1, db=db) is None
            >>> run(example())
        """
        return await _remove_record(self, operations, db, hard)

    async def delete(self, *, db: Database | None=None) -> bool:
        """Remove the record according to the model deletion policy.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table.soft_delete(name="books")
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> from asyncio import run
            >>> from narabi import Database
            >>> async def example():
            ...     db = Database("sqlite", ":memory:")
            ...     async with db.transaction():
            ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT, deleted_at TEXT)")
            ...         book = await Book.create(id=1, name="Earthsea", db=db)
            ...         assert await book.delete()
            ...         assert book.persisted and book.deleted_at is not None
            ...         assert await Book.find(1, db=db) is None
            >>> run(example())
        """
        return await remove(self, db, hard=not operations.soft_delete)

    async def destroy(self, *, db: Database | None=None) -> bool:
        """Permanently remove the record from storage.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table.soft_delete(name="books")
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> from asyncio import run
            >>> from narabi import Database
            >>> async def example():
            ...     db = Database("sqlite", ":memory:")
            ...     async with db.transaction():
            ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT, deleted_at TEXT)")
            ...         book = await Book.create(id=1, name="Earthsea", db=db)
            ...         assert await book.destroy()
            ...         assert not book.persisted
            ...         assert await db.execute("SELECT id FROM books", fetch=True) == []
            >>> run(example())
        """
        return await remove(self, db, hard=True)

    cls.delete = delete
    if operations.soft_delete:
        cls.destroy = destroy
        _configure_restoration(cls, hooks, write_operation)


@dataclass(frozen=True)
class _DeletionOperations:
    """Carry the model and hooks used for deletion.

    Examples
    --------

        >>> _DeletionOperations(object, None, None, False).soft_delete
        False
    """
    model: Any
    hooks: Lifecycle
    write_operation: _WriteOperation
    soft_delete: bool


async def _remove_record(instance: Any, operations: _DeletionOperations, db: Database | None, hard: bool) -> bool:
    """Delete a saved record and dispatch its lifecycle hooks.

    Examples
    --------

        >>> from asyncio import run
        >>> run(_remove_record(object(), None, None, True))
        False
    """
    state = getattr(instance, "_record_state", None)
    if state is None:
        return False
    database = database_for(state, db)
    async with operations.write_operation(database):
        await operations.hooks.run(instance, "before", "delete")
        affected = await _delete_record(instance, operations, state, database, hard)
        if affected and operations.hooks.has_persistence_hooks:
            operations.hooks.schedule_completion(database, instance)
            await operations.hooks.run(instance, "after", "delete")
        return affected


async def _delete_record(instance: Any, operations: _DeletionOperations, state: PersistenceState, database: Database, hard: bool) -> bool:
    """Choose between physical deletion and setting the deletion timestamp.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock, patch
        >>> with patch(__name__ + ".set_deleted", new_callable=AsyncMock) as mark:
        ...     _ = run(_delete_record("entry", None, None, "db", False))
        ...     mark.assert_awaited_once_with("entry", True, db="db")
        ...     assert mark.await_count == 1
        ...
    """
    if hard:
        return await _destroy_row(operations.model, instance, state, database)
    return await set_deleted(instance, True, db=database)


def _configure_restoration(cls: Any, hooks: Lifecycle, write_operation: _WriteOperation) -> None:
    """Attach the operation that restores soft-deleted records.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table.soft_delete(name="books")
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> from asyncio import run
        >>> from narabi import Database
        >>> async def example():
        ...     db = Database("sqlite", ":memory:")
        ...     async with db.transaction():
        ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT, deleted_at TEXT)")
        ...         book = await Book.create(id=1, name="Earthsea", db=db)
        ...         assert await book.delete()
        ...         assert await Book.find(1, db=db) is None
        ...         assert await book.restore()
        ...         assert (await Book.find(1, db=db)).name == "Earthsea"
        >>> run(example())
    """

    async def restore(self, *, db: Database | None=None) -> bool:
        """Restore a logically deleted record to normal queries.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table.soft_delete(name="books")
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> from asyncio import run
            >>> from narabi import Database
            >>> async def example():
            ...     db = Database("sqlite", ":memory:")
            ...     async with db.transaction():
            ...         await db.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, name TEXT, deleted_at TEXT)")
            ...         book = await Book.create(id=1, name="Earthsea", db=db)
            ...         assert await book.delete()
            ...         assert await Book.find(1, db=db) is None
            ...         assert await book.restore()
            ...         assert (await Book.find(1, db=db)).name == "Earthsea"
            >>> run(example())
        """
        state = getattr(self, "_record_state", None)
        if state is None:
            return False
        database = database_for(state, db)
        async with write_operation(database):
            affected = await set_deleted(self, False, db=database)
            if affected and hooks.has_persistence_hooks:
                hooks.schedule_completion(database, self)
            return affected

    cls.restore = restore
    cls.with_deleted = WithDeleted()


async def _destroy_row(model: Any, instance: Any, state: PersistenceState, database: Database) -> bool:
    """Delete the stored row and clear persistence state on the instance.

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
        ...         assert await book.delete()
        ...         assert not book.persisted and await Book.find(1, db=db) is None
        >>> run(example())
    """
    key = model._record_key
    automatic = model._record_automatic_key is not None
    optimistic_lock = model._record_optimistic_lock
    condition, target = write_target(model, state, database)
    affected = await database.execute(f"DELETE FROM {model._record_table} WHERE {condition}", target)
    if optimistic_lock and not affected:
        raise StaleRecordError(model)
    managed = {VERSION: instance.version} if optimistic_lock else None
    restore_on_rollback(instance, database, state, (key, getattr(instance, key)), managed)
    instance._record_state = None
    if optimistic_lock:
        assign_fields(instance, {VERSION: None})
    if automatic:
        assign_fields(instance, {key: None})
    return bool(affected)
