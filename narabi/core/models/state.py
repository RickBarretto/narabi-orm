"""Track loaded values and restore in-memory state when a write rolls back.

Separate pending Python edits from the values last loaded or saved. This
lets change tracking report what would be written and lets rollback restore
the saved snapshot without treating every local edit as committed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import Any

import attrs

from ..database import Database, database_for
from ..relations.references import clear_relationship_cache, field_value
from .lifecycle import assign_fields


@attrs.frozen
class PersistenceState:
    """Store the database, saved primary key, and original field values.

    Examples
    --------

        >>> db = Database("sqlite", ":memory:")
        >>> snapshot = PersistenceState(db, 3, {"id": 3, "name": "Earthsea"})
        >>> snapshot.key, snapshot.original["name"]
        (3, 'Earthsea')
    """
    database: Database
    key: object
    original: dict


def field_values(instance: object, names: Iterable[str]) -> dict[str, object]:
    """Read model fields without following reference descriptors.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> field_values(Book(id=1, name="Earthsea"), ("name",))
        {'name': 'Earthsea'}
    """
    return {name: field_value(instance, name) for name in names}


def restore_on_rollback(instance: Any, database: Database, state: PersistenceState | None, key_value: tuple[str, object], managed: Mapping[str, object] | None=None) -> None:
    """Restore the saved snapshot, key, and managed fields on rollback.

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
        ...         book = Book(name="Earthsea")
        ...         try:
        ...             async with db.transaction():
        ...                 await book.save(db=db)
        ...                 assert book.persisted
        ...                 raise RuntimeError("cancel")
        ...         except RuntimeError:
        ...             pass
        ...         assert not book.persisted and book.id is None
        >>> run(example())
    """
    key, value = key_value

    def restore() -> None:
        """Restore the in-memory values on rollback.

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
            ...         book = Book(name="Earthsea")
            ...         try:
            ...             async with db.transaction():
            ...                 await book.save(db=db)
            ...                 assert book.persisted
            ...                 raise RuntimeError("cancel")
            ...         except RuntimeError:
            ...             pass
            ...         assert not book.persisted and book.id is None
            >>> run(example())
        """
        instance._record_state = state
        assign_fields(instance, {key: value})
        if managed:
            assign_fields(instance, managed)

    database._on_rollback(restore)


def configure_state(cls: Any) -> None:
    """Expose the current snapshot and support refreshing a record.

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
        ...         assert book.persisted and book.changes == {"name": ("Earthsea", "Tehanu")}
        >>> run(example())
    """
    names = cls._record_fields

    cls.persisted = property(_is_persisted)
    cls.changed = property(lambda instance: _is_changed(instance, names))
    cls.changes = property(lambda instance: _changes(instance, names))
    cls.discard_changes = _discard_changes
    _configure_refresh(cls)


def _is_persisted(instance: object) -> bool:
    """Check whether a record has a saved snapshot.

    Examples
    --------

        >>> _is_persisted(object())
        False
    """
    return getattr(instance, "_record_state", None) is not None


def _is_changed(instance: object, names: Iterable[str]) -> bool:
    """Compare current fields to the saved snapshot.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> instance = SimpleNamespace(name="New", _record_state=SimpleNamespace(original={"name": "Old"}))
        >>> _is_changed(instance, ("name",))
        True
    """
    state = getattr(instance, "_record_state", None)
    return state is not None and field_values(instance, names) != state.original


def _changes(instance: object, names: Iterable[str]) -> dict[str, tuple[object, object]]:
    """Return the saved and current values for edited fields.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> instance = SimpleNamespace(name="New", _record_state=SimpleNamespace(original={"name": "Old"}))
        >>> _changes(instance, ("name",))
        {'name': ('Old', 'New')}
    """
    state = getattr(instance, "_record_state", None)
    if state is None:
        return {}
    return {
        name: (deepcopy(state.original[name]), deepcopy(value))
        for name, value in field_values(instance, names).items()
        if value != state.original[name]
    }


def _discard_changes(instance: object) -> None:
    """Restore the fields from the saved snapshot.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> instance = SimpleNamespace(name="New", _record_state=SimpleNamespace(original={"name": "Old"}))
        >>> _discard_changes(instance)
        >>> instance.name
        'Old'
    """
    state = getattr(instance, "_record_state", None)
    if state is not None:
        assign_fields(instance, deepcopy(state.original))


def _configure_refresh(cls: Any) -> None:
    """Refresh a record by its saved key and preserve the rollback snapshot.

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
        ...         try:
        ...             async with db.transaction():
        ...                 await db.execute("UPDATE books SET name = ?", ("Tehanu",))
        ...                 await book.refresh()
        ...                 assert book.name == "Tehanu"
        ...                 raise RuntimeError("cancel")
        ...         except RuntimeError:
        ...             pass
        ...         assert book.name == "Earthsea" and not book.changed
        >>> run(example())
    """
    key = cls._record_key
    names = cls._record_fields
    soft_delete = cls._record_soft_delete

    async def refresh(self, *, db: Database | None=None) -> None:
        """Reload the saved row using its database and key.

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
            ...         await db.execute("UPDATE books SET name = ?", ("Tehanu",))
            ...         await book.refresh()
            ...         assert book.name == "Tehanu"
            >>> run(example())
        """
        state = getattr(self, "_record_state", None)
        if state is None:
            raise LookupError("Cannot refresh an unsaved record")
        database = database_for(state, db)
        fresh = await _fresh_record(self, key, state, database, soft_delete)
        if fresh is None:
            raise LookupError("The saved record no longer exists")
        previous = field_values(self, names)

        def restore() -> None:
            """Restore the in-memory values on rollback.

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
                ...         try:
                ...             async with db.transaction():
                ...                 await db.execute("UPDATE books SET name = ?", ("Tehanu",))
                ...                 await book.refresh()
                ...                 assert book.name == "Tehanu"
                ...                 raise RuntimeError("cancel")
                ...         except RuntimeError:
                ...             pass
                ...         assert book.name == "Earthsea" and not book.changed
                >>> run(example())
            """
            assign_fields(self, previous)
            self._record_state = state

        database._on_rollback(restore)
        assign_fields(self, field_values(fresh, names))
        self._record_state = fresh._record_state
        clear_relationship_cache(self)

    cls.refresh = refresh


async def _fresh_record(instance: Any, key: str, state: PersistenceState, database: Database, soft_delete: bool) -> Any:
    """Load the saved row, including soft deleted rows when enabled.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> class Book:
        ...     find = AsyncMock(return_value="saved")
        ...
        >>> run(_fresh_record(Book(), "id", SimpleNamespace(key=2), None, False))
        'saved'
    """
    if soft_delete:
        return await type(instance).where(db=database, **{key: state.key}).with_deleted.first()
    return await type(instance).find(state.key, db=database)
