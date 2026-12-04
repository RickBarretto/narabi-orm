"""Track loaded values and restore in-memory state when a write rolls back.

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
...         book.name = "Tehanu"
...         assert book.changed
>>> run(example())
"""

from copy import deepcopy

import attrs

from ..database import Database, database_for
from ..relations.references import clear_relationship_cache, field_value
from .lifecycle import assign_fields


@attrs.frozen
class PersistenceState:
    """Store the database, saved primary key, and original field values.

    >>> db = Database("sqlite", ":memory:")
    >>> snapshot = PersistenceState(db, 3, {"id": 3, "name": "Earthsea"})
    >>> snapshot.key, snapshot.original["name"]
    (3, 'Earthsea')
    """
    database: Database
    key: object
    original: dict


def field_values(instance, names):
    """Read model fields without following reference descriptors.

    >>> from narabi import Primary, table
    >>> @table
    ... class Book:
    ...     id: Primary[int]
    ...     name: str
    >>> field_values(Book(id=1, name="Earthsea"), ("name",))
    {'name': 'Earthsea'}
    """
    return {name: field_value(instance, name) for name in names}


def restore_on_rollback(instance, database, state, key, value, managed=None):
    """Restore the saved snapshot, key, and managed fields on rollback.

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
    def restore():
        """Restore the in-memory values on rollback.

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


def configure_state(cls):
    """Expose the current snapshot and support refreshing a record.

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

    @property
    def persisted(self):
        """Report whether the instance represents a saved row.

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
        ...         assert not Book(id=2, name="Tehanu").persisted
        >>> run(example())
        """
        return getattr(self, "_record_state", None) is not None

    @property
    def changes(self):
        """Return saved and current values for each changed field.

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
        ...         assert book.changes == {"name": ("Earthsea", "Tehanu")}
        >>> run(example())
        """
        state = getattr(self, "_record_state", None)
        if state is None:
            return {}
        return {
            name: (deepcopy(state.original[name]), deepcopy(value))
            for name, value in field_values(self, names).items()
            if value != state.original[name]
        }

    @property
    def changed(self):
        """Report whether field values differ from the saved snapshot.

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
        ...         assert not book.changed
        ...         book.name = "Tehanu"
        ...         assert book.changed
        >>> run(example())
        """
        state = getattr(self, "_record_state", None)
        return state is not None and field_values(self, names) != state.original

    def discard_changes(self):
        """Restore the saved field values in memory.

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
        ...         book.discard_changes()
        ...         assert book.name == "Earthsea" and not book.changed
        >>> run(example())
        """
        state = getattr(self, "_record_state", None)
        if state is not None:
            assign_fields(self, deepcopy(state.original))

    cls.persisted = persisted
    cls.changed = changed
    cls.changes = changes
    cls.discard_changes = discard_changes
    _configure_refresh(cls)


def _configure_refresh(cls):
    """Refresh a record by its saved key and preserve the rollback snapshot.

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

    async def refresh(self, *, db=None):
        """Reload the saved row using its database and key.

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
        if soft_delete:
            fresh = await type(self).where(db=database, **{key: state.key}).with_deleted.first()
        else:
            fresh = await type(self).find(state.key, db=database)
        if fresh is None:
            raise LookupError("The saved record no longer exists")
        previous = field_values(self, names)

        def restore():
            """Restore the in-memory values on rollback.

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
