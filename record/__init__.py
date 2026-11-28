from copy import deepcopy
from functools import wraps
from typing import get_args, get_type_hints, get_origin

import attrs

from .database import Database, default_database, identifier, use_database
from .defaults import Factory, Now, UUID4, UUID7, configure_defaults
from .fields import AutoIncrement, Increment, Indexed, Length, Primary, Range, Unique, describe
from .serialization import configure_serialization
from .validation import FieldError, ValidationError, ValidationResult, configure_validation
from .validation import convert, normalize, validate

__all__ = [
    "AutoIncrement", "Database", "Factory", "Increment", "Indexed", "Length", "Now",
    "Primary", "Range", "UUID4", "UUID7", "Unique",
    "FieldError", "ValidationError", "ValidationResult", "belongs_to", "convert", "has_many",
    "normalize", "record", "table", "use_database", "validate",
]


@attrs.frozen
class Query:
    model: type
    database: Database
    filters: tuple = ()
    ordering: tuple | None = None
    maximum: int | None = None

    def _field(self, name):
        if name not in self.model._record_fields:
            raise ValueError(f"Unknown field: {name}")
        return identifier(name)

    def where(self, **values):
        for name in values:
            self._field(name)
        return attrs.evolve(self, filters=self.filters + tuple(values.items()))

    def order_by(self, name, *, descending=False):
        return attrs.evolve(self, ordering=(self._field(name), descending))

    def limit(self, amount):
        if type(amount) is not int or amount < 0:
            raise ValueError("Limit must be a nonnegative integer")
        return attrs.evolve(self, maximum=amount)

    def _select(self):
        names = ", ".join(map(identifier, self.model._record_fields))
        sql = f"SELECT {names} FROM {self.model._record_table}"
        params = []
        predicates = []
        for name, value in self.filters:
            if value is None:
                predicates.append(f"{identifier(name)} IS NULL")
            else:
                predicates.append(f"{identifier(name)} = {self.database.placeholder}")
                params.append(value)
        if predicates:
            sql += " WHERE " + " AND ".join(predicates)
        if self.ordering:
            name, descending = self.ordering
            sql += f" ORDER BY {name}" + (" DESC" if descending else " ASC")
        if self.maximum is not None:
            sql += f" LIMIT {self.database.placeholder}"
            params.append(self.maximum)
        return sql, params

    async def all(self):
        sql, params = self._select()
        rows = await self.database.execute(sql, params, fetch=True)
        return [self.model._record_from_row(row, self.database) for row in rows]

    async def first(self):
        rows = await self.limit(0 if self.maximum == 0 else 1).all()
        return rows[0] if rows else None

    async def count(self):
        sql, params = self._select()
        rows = await self.database.execute(
            f"SELECT COUNT(*) FROM ({sql}) AS records", params, fetch=True
        )
        return rows[0][0]


def record(model=None, *, table=None):
    """Construct a data record, with compatibility for existing primary-key models."""

    def decorate(cls):
        hints = get_type_hints(cls)
        metadata = {name: describe(hint) for name, hint in hints.items()}
        if table is not None or any((Primary,) in field.markers for field in metadata.values()):
            return _persistent(cls, table, metadata)
        configure_defaults(cls, metadata)
        cls = attrs.define(cls, slots=False, auto_attribs=True)
        cls._record_metadata = metadata
        configure_validation(cls, metadata)
        configure_serialization(cls, metadata)
        return cls

    return decorate if model is None else decorate(model)


def table(model=None, *, name=None):
    """Declare a persistent model."""

    def decorate(cls):
        metadata = {field: describe(hint) for field, hint in get_type_hints(cls).items()}
        return _persistent(cls, name, metadata)

    return decorate if model is None else decorate(model)


@attrs.frozen
class _PersistenceState:
    database: Database
    key: object
    original: dict


def _persistent(cls, table, metadata):
    keys = [name for name, field in metadata.items() if (Primary,) in field.markers]
    if len(keys) != 1:
        raise TypeError(f"{cls.__name__} needs exactly one Primary field")
    key = keys[0]
    automatic = isinstance(getattr(cls, key, None), Increment)
    if automatic:
        setattr(cls, key, attrs.field(default=None, kw_only=True, alias=key))
    configure_defaults(cls, metadata)
    cls = attrs.define(cls, slots=False, auto_attribs=True)
    cls._record_metadata = metadata
    automatic_key = key if automatic else None
    cls._record_automatic_key = automatic_key
    prepare = configure_validation(cls, metadata, automatic_key=automatic_key)
    configure_serialization(cls, metadata, automatic_key=automatic_key)
    names = tuple(field.name for field in attrs.fields(cls) if field.init)
    aliases = {field.name: field.alias for field in attrs.fields(cls) if field.init}
    cls._record_fields = names
    cls._record_table_name = table if table is not None else cls.__name__.lower()
    cls._record_table = identifier(cls._record_table_name)
    cls._record_key = key
    primary = identifier(key)

    def field_values(instance):
        return {name: getattr(instance, name) for name in names}

    def apply_values(instance, values):
        for name, value in values.items():
            setattr(instance, name, value)

    @property
    def persisted(self):
        return getattr(self, "_record_state", None) is not None

    @property
    def changes(self):
        state = getattr(self, "_record_state", None)
        if state is None:
            return {}
        return {
            name: (deepcopy(state.original[name]), deepcopy(value))
            for name, value in field_values(self).items()
            if value != state.original[name]
        }

    @property
    def changed(self):
        state = getattr(self, "_record_state", None)
        return state is not None and field_values(self) != state.original

    def discard_changes(self):
        state = getattr(self, "_record_state", None)
        if state is not None:
            apply_values(self, deepcopy(state.original))

    async def refresh(self, *, db=None):
        state = getattr(self, "_record_state", None)
        if state is None:
            raise LookupError("Cannot refresh an unsaved record")
        database = _database_for(state, db)
        fresh = await type(self).find(state.key, db=database)
        if fresh is None:
            raise LookupError("The saved record no longer exists")
        previous = field_values(self)

        def restore():
            apply_values(self, previous)
            self._record_state = state

        database._on_rollback(restore)
        apply_values(self, field_values(fresh))
        self._record_state = fresh._record_state

    def restore_on_rollback(instance, database, state, value):
        def restore():
            instance._record_state = state
            setattr(instance, key, value)

        database._on_rollback(restore)

    @classmethod
    def from_row(cls, row, database):
        values = {
            aliases[name]: bool(value) if metadata[name].type is bool and value is not None else value
            for name, value in zip(names, row)
        }
        result = cls(**values)
        result._record_state = _PersistenceState(
            database, getattr(result, key), deepcopy(field_values(result)),
        )
        return result

    @classmethod
    def where(cls, *, db=None, **values):
        return Query(cls, db or default_database()).where(**values)

    @classmethod
    async def find(cls, value, *, db=None):
        return await cls.where(db=db, **{key: value}).first()

    @classmethod
    async def create(cls, *, db=None, **values):
        instance = cls(**values)
        await instance.save(db=db)
        return instance

    @classmethod
    async def require(cls, value, *, db=None):
        instance = await cls.find(value, db=db)
        if instance is None:
            raise LookupError(f"No {cls.__name__} record found")
        return instance

    @classmethod
    async def find_by(cls, *, db=None, **values):
        return await cls.where(db=db, **values).order_by(key).first()

    async def update(self, *, db=None, **values):
        for name in values:
            if name not in aliases:
                raise ValueError(f"Unknown field: {name}")
        apply_values(self, values)
        await self.save(db=db)
        return self

    async def save(self, *, db=None):
        state = getattr(self, "_record_state", None)
        values, result = await prepare(self)
        if not result.valid:
            raise ValidationError(result.errors)
        database = _database_for(state, db)
        placeholder = database.placeholder
        current_key = values[key]
        original = deepcopy(values)
        if state is None:
            if automatic and current_key is None:
                del values[key]
            if values:
                columns = ", ".join(map(identifier, values))
                markers = ", ".join([placeholder] * len(values))
                insert = f"({columns}) VALUES ({markers})"
            else:
                insert = "DEFAULT VALUES"
            rows = await database.execute(
                f"INSERT INTO {cls._record_table} {insert} RETURNING {primary}",
                tuple(values.values()), fetch=True,
            )
            restore_on_rollback(self, database, state, getattr(self, key))
            setattr(self, key, rows[0][0])
        else:
            if current_key != state.key:
                raise ValueError("The ID of a saved record cannot change")
            del values[key]
            if values:
                assignments = ", ".join(
                    f"{identifier(name)} = {placeholder}" for name in values
                )
                affected = await database.execute(
                    f"UPDATE {cls._record_table} SET {assignments} "
                    f"WHERE {primary} = {placeholder}",
                    (*values.values(), current_key),
                )
                if not affected:
                    raise LookupError("The saved record no longer exists")
            restore_on_rollback(self, database, state, getattr(self, key))
        values.pop(key, None)
        apply_values(self, values)
        saved_key = getattr(self, key)
        original[key] = saved_key
        self._record_state = _PersistenceState(database, saved_key, original)

    async def delete(self, *, db=None):
        state = getattr(self, "_record_state", None)
        if state is None:
            return False
        database = _database_for(state, db)
        affected = await database.execute(
            f"DELETE FROM {cls._record_table} WHERE {primary} = {database.placeholder}",
            (state.key,),
        )
        restore_on_rollback(self, database, state, getattr(self, key))
        self._record_state = None
        if automatic:
            setattr(self, key, None)
        return bool(affected)

    cls._record_from_row = from_row
    cls.where = where
    cls.find = find
    cls.find_by = find_by
    cls.require = require
    cls.create = create
    cls.update = update
    cls.save = save
    cls.delete = delete
    cls.persisted = persisted
    cls.changed = changed
    cls.changes = changes
    cls.discard_changes = discard_changes
    cls.refresh = refresh
    return cls


def _database_for(state, requested):
    if state is None:
        return requested or default_database()
    if requested is not None and requested is not state.database:
        raise ValueError("Record belongs to another database")
    return state.database


def _relationship_field(model, related):
    table = model._record_table_name
    if table.endswith("ies"):
        singular = table[:-3] + "y"
    elif table.endswith(("sses", "shes", "ches", "xes", "zes")):
        singular = table[:-2]
    elif table.endswith("s") and not table.endswith("ss"):
        singular = table[:-1]
    else:
        singular = table
    for prefix in (singular, table):
        name = f"{prefix}_{model._record_key}"
        if name in related._record_fields:
            return name
    raise ValueError(f"Could not find a field linking {related.__name__} to {model.__name__}")


def has_many(method=None, *, via=None):
    """Fill in an empty method annotated with a list of related records."""

    def decorate(method):
        @wraps(method)
        async def fetch(self, *, db=None):
            value = getattr(self, self._record_key)
            if value is None:
                return []
            hint = get_type_hints(method)["return"]
            if get_origin(hint) is not list or len(get_args(hint)) != 1:
                raise TypeError("A has_many method must return list[RecordType]")
            target, = get_args(hint)
            field = via or _relationship_field(type(self), target)
            database = _database_for(getattr(self, "_record_state", None), db)
            return await target.where(db=database, **{field: value}).all()

        fetch._record_relationship = True
        return fetch

    return decorate if method is None else decorate(method)


def belongs_to(method=None, *, via=None):
    """Fill in an empty method annotated with its related record."""

    def decorate(method):
        @wraps(method)
        async def fetch(self, *, db=None):
            hint = get_type_hints(method)["return"]
            targets = [target for target in get_args(hint) if target is not type(None)]
            target = targets[0] if len(targets) == 1 else hint
            if not hasattr(target, "_record_key"):
                raise TypeError("A belongs_to method must return a record type")
            field = via or _relationship_field(target, type(self))
            value = getattr(self, field)
            if value is None:
                return None
            database = _database_for(getattr(self, "_record_state", None), db)
            return await target.find(value, db=database)

        fetch._record_relationship = True
        return fetch

    return decorate if method is None else decorate(method)
