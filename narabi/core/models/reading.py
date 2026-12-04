"""Load persistent records and expose relation shortcuts on table classes."""

from copy import deepcopy

from ..query import Relation
from .lifecycle import assign_fields
from .optimistic import VERSION
from .state import PersistenceState, field_values
from .timestamps import decode_datetime


class _RelationProperty:
    """Resolve query shortcuts against the class that accesses them.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> assert Book.all.model is Book
    """
    def __init__(self, name=None):
        """Select the relation property to expose on a model.

        Examples
        --------

            >>> shortcut = _RelationProperty("count")
            >>> shortcut.name
            'count'
        """
        self.name = name

    def __get__(self, instance, owner):
        """Construct a fresh relation for the owning model.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> assert Book.all is not Book.all
            >>> assert Book.all.model is Book
        """
        relation = Relation(owner)
        return relation if self.name is None else getattr(relation, self.name)


def _configure_hydration(cls, aliases, date_fields):
    """Attach the constructor for database rows.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> from narabi import Database
        >>> db = Database("sqlite", ":memory:")
        >>> book = Book._record_from_row((1, "Earthsea"), db)
        >>> book.id, book.name, book.persisted
        (1, 'Earthsea', True)
    """
    key = cls._record_key
    columns = cls._record_columns
    value_fields = cls._record_value_fields
    metadata = cls._record_metadata
    names = cls._record_fields
    optimistic_lock = cls._record_optimistic_lock

    @classmethod
    def from_row(cls, row, database):
        """Decode storage values, run the constructor, and capture a saved snapshot.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> from narabi import Database
            >>> db = Database("sqlite", ":memory:")
            >>> book = Book._record_from_row((1, "Earthsea"), db)
            >>> book.id, book.name, book.persisted
            (1, 'Earthsea', True)
        """
        values = dict(zip(columns, row, strict=False))
        for name, mapping in value_fields.items():
            values[name] = mapping.load(values)
        result = cls(**{
            alias: bool(values[name]) if metadata[name].type is bool and values[name] is not None else values[name]
            for name, alias in aliases.items()
        })
        assign_fields(result, {name: decode_datetime(values[name]) for name in date_fields})
        if optimistic_lock:
            assign_fields(result, {VERSION: values[VERSION]})
        result._record_state = PersistenceState(
            database, getattr(result, key), deepcopy(field_values(result, names)),
        )
        return result

    cls._record_from_row = from_row


def configure_reads(cls, aliases, date_fields):
    """Attach row hydration and relation constructors to a table class.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> assert Book.all.model is Book
        >>> Book.where(id=1).filters
        (('id', 1),)
    """
    key = cls._record_key
    _configure_hydration(cls, aliases, date_fields)
    cls.where, cls.order_by = _configure_relation_methods()
    cls.avg, cls.sum, cls.select = _configure_aggregate_methods()
    cls.find, cls.find_by, cls.require = _configure_lookup_methods(key)
    cls.all = _RelationProperty()
    cls.count = _RelationProperty("count")
    cls.exists = _RelationProperty("exists")


def _configure_relation_methods():
    """Build the query construction methods attached to a model.

    Examples
    --------

        >>> [method.__func__.__name__ for method in _configure_relation_methods()]
        ['where', 'order_by']
    """
    @classmethod
    def where(cls, *predicates, db=None, **values):
        """Build a relation filtered by predicates and field values.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> Book.where(name="Earthsea").filters
            (('name', 'Earthsea'),)
        """
        return Relation(cls, db).where(*predicates, **values)
    @classmethod
    def order_by(cls, name, *, descending=False, db=None):
        """Build a relation with the requested ordering.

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
            ...         await db.execute("INSERT INTO books VALUES (2, 'Tehanu'), (1, 'Earthsea')")
            ...         assert [book.id for book in await Book.order_by("name", descending=True, db=db)] == [2, 1]
            >>> run(example())
        """
        return Relation(cls, db).order_by(name, descending=descending)
    return where, order_by

def _configure_aggregate_methods():
    """Build the aggregate and projection methods attached to a model.

    Examples
    --------

        >>> [method.__func__.__name__ for method in _configure_aggregate_methods()]
        ['avg', 'sum', 'select']
    """
    @classmethod
    async def avg(cls, field, *, db=None):
        """Return the mean of a column across the visible rows.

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
            ...         await db.execute("INSERT INTO books VALUES (2, 'Tehanu'), (1, 'Earthsea')")
            ...         assert await Book.avg("id", db=db) == 1.5
            >>> run(example())
        """
        return await Relation(cls, db).avg(field)
    @classmethod
    async def sum(cls, field, *, db=None):
        """Return the sum of a column across the visible rows.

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
            ...         await db.execute("INSERT INTO books VALUES (2, 'Tehanu'), (1, 'Earthsea')")
            ...         assert await Book.sum("id", db=db) == 3
            >>> run(example())
        """
        return await Relation(cls, db).sum(field)
    @classmethod
    async def select(cls, target, *, db=None):
        """Project visible rows into instances of the requested type.

        Examples
        --------

            >>> from narabi import record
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
            ...         await db.execute("INSERT INTO books VALUES (2, 'Tehanu'), (1, 'Earthsea')")
            ...         @record
            ...         class Label:
            ...             name: str
            ...         labels = await Book.select(Label, db=db)
            ...         assert sorted(label.name for label in labels) == ["Earthsea", "Tehanu"]
            >>> run(example())
        """
        return await Relation(cls, db).select(target)
    return avg, sum, select

def _configure_lookup_methods(key):
    """Build lookup methods bound to the primary key field.

    Examples
    --------

        >>> [method.__func__.__name__ for method in _configure_lookup_methods("id")]
        ['find', 'find_by', 'require']
    """
    @classmethod
    async def find(cls, value, *, db=None):
        """Look up a visible row by its primary key.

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
            ...         await db.execute("INSERT INTO books VALUES (2, 'Tehanu'), (1, 'Earthsea')")
            ...         assert (await Book.find(1, db=db)).name == "Earthsea"
            ...         assert await Book.find(3, db=db) is None
            >>> run(example())
        """
        return await cls.where(db=db, **{key: value}).first()
    @classmethod
    async def require(cls, value, *, db=None):
        """Look up a row by primary key and raise if it is missing.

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
            ...         await db.execute("INSERT INTO books VALUES (2, 'Tehanu'), (1, 'Earthsea')")
            ...         assert (await Book.require(1, db=db)).name == "Earthsea"
            ...         try:
            ...             await Book.require(3, db=db)
            ...         except LookupError as error:
            ...             return str(error)
            >>> run(example())
            'No Book record found'
        """
        instance = await cls.find(value, db=db)
        if instance is None:
            raise LookupError(f"No {cls.__name__} record found")
        return instance
    @classmethod
    async def find_by(cls, *, db=None, **values):
        """Return the matching row with the lowest primary key.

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
            ...         await db.execute("INSERT INTO books VALUES (2, 'Tehanu'), (1, 'Earthsea')")
            ...         await db.execute("INSERT INTO books VALUES (3, 'Earthsea')")
            ...         assert (await Book.find_by(name="Earthsea", db=db)).id == 1
            >>> run(example())
        """
        return await cls.where(db=db, **values).order_by(key).first()
    return find, find_by, require
