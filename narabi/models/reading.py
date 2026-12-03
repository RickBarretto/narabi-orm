"""Load persistent records and expose relation shortcuts on table classes.

Example scenario: model_declaration_and_persistence
"""

from copy import deepcopy

from ..query import Relation
from .lifecycle import assign_fields
from .optimistic import VERSION
from .state import PersistenceState, field_values
from .timestamps import decode_datetime


class _RelationProperty:
    """Resolve query shortcuts against the class that accesses them.

    Example scenario: model_declaration_and_persistence
    """
    def __init__(self, name=None):
        """Select the relation property to expose on a model.

        Example scenario: model_declaration_and_persistence
        """
        self.name = name

    def __get__(self, instance, owner):
        """Construct a fresh relation for the owning model.

        Example scenario: model_declaration_and_persistence
        """
        relation = Relation(owner)
        return relation if self.name is None else getattr(relation, self.name)


def _configure_hydration(cls, aliases, date_fields):
    """Attach the constructor for database rows.

    Example scenario: model_declaration_and_persistence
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

        Example scenario: model_declaration_and_persistence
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

    Example scenario: model_declaration_and_persistence
    """
    key = cls._record_key
    _configure_hydration(cls, aliases, date_fields)

    @classmethod
    def where(cls, *predicates, db=None, **values):
        """Build a relation filtered by predicates and field values.

        Example scenario: model_declaration_and_persistence
        """
        return Relation(cls, db).where(*predicates, **values)

    @classmethod
    def order_by(cls, name, *, descending=False, db=None):
        """Build a relation with the requested ordering.

        Example scenario: model_declaration_and_persistence
        """
        return Relation(cls, db).order_by(name, descending=descending)

    @classmethod
    async def avg(cls, field, *, db=None):
        """Return the mean of a column across the visible rows.

        Example scenario: model_declaration_and_persistence
        """
        return await Relation(cls, db).avg(field)

    @classmethod
    async def sum(cls, field, *, db=None):
        """Return the sum of a column across the visible rows.

        Example scenario: model_declaration_and_persistence
        """
        return await Relation(cls, db).sum(field)

    @classmethod
    async def select(cls, target, *, db=None):
        """Project visible rows into instances of the requested type.

        Example scenario: model_declaration_and_persistence
        """
        return await Relation(cls, db).select(target)

    @classmethod
    async def find(cls, value, *, db=None):
        """Look up a visible row by its primary key.

        Example scenario: model_declaration_and_persistence
        """
        return await cls.where(db=db, **{key: value}).first()

    @classmethod
    async def require(cls, value, *, db=None):
        """Look up a row by primary key and raise if it is missing.

        Example scenario: model_declaration_and_persistence
        """
        instance = await cls.find(value, db=db)
        if instance is None:
            raise LookupError(f"No {cls.__name__} record found")
        return instance

    @classmethod
    async def find_by(cls, *, db=None, **values):
        """Return the matching row with the lowest primary key.

        Example scenario: model_declaration_and_persistence
        """
        return await cls.where(db=db, **values).order_by(key).first()

    cls.all = _RelationProperty()
    cls.count = _RelationProperty("count")
    cls.exists = _RelationProperty("exists")
    cls.avg = avg
    cls.sum = sum
    cls.select = select
    cls.where = where
    cls.order_by = order_by
    cls.find = find
    cls.find_by = find_by
    cls.require = require
