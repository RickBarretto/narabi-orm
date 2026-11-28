from contextlib import nullcontext
from copy import deepcopy
from functools import wraps
from typing import get_args, get_type_hints, get_origin

import attrs

from .database import Database, database_for, identifier, use_database
from .defaults import Factory, Now, UUID4, UUID7, configure_defaults
from .expressions import it
from .fields import AutoIncrement, Increment, Indexed, Length, Personal, Primary, Private, Range, Ref, Sensitive, Unique
from .lifecycle import after, before, configure_lifecycle, on
from .migrations import migrate, rollback, seed, transform, verify
from .privacy import redact_fields
from .references import ReferenceField, clear_relationship_cache, field_value, model_fields, register_model
from .relation import Relation
from .relationships import has_many, relationship_field
from .scopes import scope
from .serialization import configure_serialization
from .soft_delete import DELETED_AT, WithDeleted, set_deleted
from .timestamps import PERSISTENCE_TIMESTAMPS, add_managed_datetimes, decode_datetime, encode_datetime, utc_now
from .validation import FieldError, ValidationError, ValidationResult, configure_validation
from .validation import convert, normalize, validate

__all__ = [
    "AutoIncrement", "Database", "Factory", "Increment", "Indexed", "Length", "Now",
    "Personal", "Primary", "Private", "Range", "Ref", "Relation", "Sensitive", "UUID4", "UUID7", "Unique",
    "FieldError", "ValidationError", "ValidationResult", "belongs_to", "convert", "has_many", "it",
    "after", "before", "migrate", "normalize", "on", "record", "rollback", "scope",
    "seed", "table", "transform", "use_database", "validate", "verify",
]


# Preserve the previous import name for callers that used it directly.
Query = Relation


class _RelationProperty:
    def __init__(self, name=None):
        self.name = name

    def __get__(self, instance, owner):
        relation = Relation(owner)
        return relation if self.name is None else getattr(relation, self.name)


def record(model=None, *, table=None):
    """Construct a data record, with compatibility for existing primary-key models."""

    def decorate(cls):
        metadata = model_fields(cls)
        if table is not None or any((Primary,) in field.markers for field in metadata.values()):
            return _persistent(cls, table, metadata)
        if any((Ref,) in field.markers for field in metadata.values()):
            raise TypeError("Ref fields require a table model")
        configure_defaults(cls, metadata)
        cls = attrs.define(cls, slots=False, auto_attribs=True, field_transformer=redact_fields(metadata))
        cls._record_metadata = metadata
        configure_validation(cls, metadata)
        configure_serialization(cls, metadata)
        configure_lifecycle(cls, {field.name for field in attrs.fields(cls)})
        return cls

    return decorate if model is None else decorate(model)


@attrs.frozen
class _Table:
    _timestamps: bool = False
    _soft_delete: bool = False

    @property
    def timestamps(self):
        return attrs.evolve(self, timestamps=True)

    @property
    def soft_delete(self):
        return attrs.evolve(self, soft_delete=True)

    def __call__(self, model=None, *, name=None, timestamps=None, soft_delete=None):
        """Declare a persistent model."""
        timestamped = self._timestamps if timestamps is None else timestamps
        logical_deletion = self._soft_delete if soft_delete is None else soft_delete

        def decorate(cls):
            return _persistent(
                cls, name, model_fields(cls), timestamps=timestamped, soft_delete=logical_deletion,
            )

        return decorate if model is None else decorate(model)


table = _Table()


@attrs.frozen
class _PersistenceState:
    database: Database
    key: object
    original: dict


def _persistent(cls, table, metadata, *, timestamps=False, soft_delete=False):
    timestamps = timestamps or "created_at" in getattr(cls, "_record_managed_fields", ())
    soft_delete = soft_delete or getattr(cls, "_record_soft_delete", False)
    managed_fields = (PERSISTENCE_TIMESTAMPS if timestamps else ()) + ((DELETED_AT,) if soft_delete else ())
    add_managed_datetimes(cls, metadata, managed_fields)
    keys = [name for name, field in metadata.items() if (Primary,) in field.markers]
    if len(keys) != 1:
        raise TypeError(f"{cls.__name__} needs exactly one Primary field")
    key = keys[0]
    automatic = isinstance(getattr(cls, key, None), Increment)
    if automatic:
        setattr(cls, key, attrs.field(default=None, kw_only=True, alias=key))
    configure_defaults(cls, metadata)
    cls = attrs.define(cls, slots=False, auto_attribs=True, field_transformer=redact_fields(metadata))
    cls._record_metadata = metadata
    cls._record_managed_fields = managed_fields
    cls._record_soft_delete = soft_delete
    automatic_key = key if automatic else None
    cls._record_automatic_key = automatic_key
    prepare = configure_validation(cls, metadata, automatic_key=automatic_key)
    configure_serialization(cls, metadata, automatic_key=automatic_key)
    names = tuple(field.name for field in attrs.fields(cls) if field.init or field.name in managed_fields)
    aliases = {field.name: field.alias for field in attrs.fields(cls) if field.init}
    cls._record_fields = names
    references = {
        name: ReferenceField(cls, name, metadata[name])
        for name in names if (Ref,) in metadata[name].markers
    }
    columns = {name: f"{name}_id" if name in references else name for name in names}
    if key in references or len(set(columns.values())) != len(columns):
        raise TypeError(f"Conflicting reference columns on {cls.__qualname__}")
    cls._record_columns = columns
    cls._record_references = references
    for name, reference in references.items():
        setattr(cls, name, reference)
    cls._record_table_name = table if table is not None else cls.__name__.lower()
    cls._record_table = identifier(cls._record_table_name)
    cls._record_key = key
    primary = identifier(columns[key])
    hooks = configure_lifecycle(cls, names)

    def field_values(instance):
        return {name: field_value(instance, name) for name in names}

    apply_values = hooks.assign

    def write_operation(database):
        return database._operation() if hooks.has_persistence_hooks else nullcontext()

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
        database = database_for(state, db)
        if soft_delete:
            fresh = await type(self).where(db=database, **{key: state.key}).with_deleted.first()
        else:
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
        clear_relationship_cache(self)

    def restore_on_rollback(instance, database, state, value, managed=None):
        def restore():
            instance._record_state = state
            apply_values(instance, {key: value})
            if managed:
                apply_values(instance, managed)

        database._on_rollback(restore)

    @classmethod
    def from_row(cls, row, database):
        values = dict(zip(names, row))
        result = cls(**{
            alias: bool(values[name]) if metadata[name].type is bool and values[name] is not None else values[name]
            for name, alias in aliases.items()
        })
        apply_values(result, {name: decode_datetime(values[name]) for name in managed_fields})
        result._record_state = _PersistenceState(
            database, getattr(result, key), deepcopy(field_values(result)),
        )
        return result

    @classmethod
    def where(cls, *predicates, db=None, **values):
        return Relation(cls, db).where(*predicates, **values)

    @classmethod
    def order_by(cls, name, *, descending=False, db=None):
        return Relation(cls, db).order_by(name, descending=descending)

    @classmethod
    async def avg(cls, field, *, db=None):
        return await Relation(cls, db).avg(field)

    @classmethod
    async def sum(cls, field, *, db=None):
        return await Relation(cls, db).sum(field)

    @classmethod
    async def select(cls, target, *, db=None):
        return await Relation(cls, db).select(target)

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
        for name, value in values.items():
            setattr(self, name, value)
        await self.save(db=db)
        return self

    async def validated_values(instance, *, prepared=None):
        values, result = await prepare(instance, prepared=prepared)
        if not result.valid:
            raise ValidationError(result.errors)
        return values

    async def save(self, *, db=None):
        state = getattr(self, "_record_state", None)
        values = await validated_values(self)
        database = database_for(state, db)
        event = "create" if state is None else "update"
        async with write_operation(database):
            if hooks.has("before", "save", event):
                prepared = deepcopy(values)
                apply_values(self, values)
                await hooks.run(self, "before", "save", event)
                values = await validated_values(self, prepared=prepared)
            await write_row(self, state, values, database)
            if hooks.has_persistence_hooks:
                hooks.schedule_completion(database, self)
                await hooks.run(self, "after", event, "save")

    async def write_row(self, state, values, database):
        placeholder = database.placeholder
        current_key = values[key]
        previous_managed = {name: getattr(self, name) for name in managed_fields}
        if timestamps:
            now = utc_now()
            if state is None:
                values["created_at"] = now
            values["updated_at"] = now
        if soft_delete and state is None:
            values[DELETED_AT] = None
        original = deepcopy(values)
        if soft_delete and state is not None:
            original[DELETED_AT] = state.original[DELETED_AT]
        if timestamps and state is not None:
            original["created_at"] = state.original["created_at"]

        def parameters():
            return tuple(
                encode_datetime(value, database.backend) if name in managed_fields else value
                for name, value in values.items()
            )

        if state is None:
            if automatic and current_key is None:
                del values[key]
            if values:
                insert_columns = ", ".join(identifier(columns[name]) for name in values)
                markers = ", ".join([placeholder] * len(values))
                insert = f"({insert_columns}) VALUES ({markers})"
            else:
                insert = "DEFAULT VALUES"
            rows = await database.execute(
                f"INSERT INTO {cls._record_table} {insert} RETURNING {primary}",
                parameters(), fetch=True,
            )
            restore_on_rollback(self, database, state, getattr(self, key), previous_managed)
            apply_values(self, {key: rows[0][0]})
        else:
            if current_key != state.key:
                raise ValueError("The ID of a saved record cannot change")
            del values[key]
            if values:
                assignments = ", ".join(
                    f"{identifier(columns[name])} = {placeholder}" for name in values
                )
                affected = await database.execute(
                    f"UPDATE {cls._record_table} SET {assignments} "
                    f"WHERE {primary} = {placeholder}",
                    (*parameters(), current_key),
                )
                if not affected:
                    raise LookupError("The saved record no longer exists")
            restore_on_rollback(self, database, state, getattr(self, key), previous_managed)
        values.pop(key, None)
        apply_values(self, values)
        if timestamps and state is not None:
            apply_values(self, {"created_at": state.original["created_at"]})
        if soft_delete and state is not None:
            apply_values(self, {DELETED_AT: state.original[DELETED_AT]})
        saved_key = getattr(self, key)
        original[key] = saved_key
        self._record_state = _PersistenceState(database, saved_key, original)

    async def destroy_row(self, state, database):
        affected = await database.execute(
            f"DELETE FROM {cls._record_table} WHERE {primary} = {database.placeholder}",
            (state.key,),
        )
        restore_on_rollback(self, database, state, getattr(self, key))
        self._record_state = None
        if automatic:
            apply_values(self, {key: None})
        return bool(affected)

    async def remove(self, db, *, hard):
        state = getattr(self, "_record_state", None)
        if state is None:
            return False
        database = database_for(state, db)
        async with write_operation(database):
            await hooks.run(self, "before", "delete")
            if hard:
                affected = await destroy_row(self, state, database)
            else:
                affected = await set_deleted(self, True, db=database)
            if affected and hooks.has_persistence_hooks:
                hooks.schedule_completion(database, self)
                await hooks.run(self, "after", "delete")
            return affected

    async def delete(self, *, db=None):
        return await remove(self, db, hard=not soft_delete)

    async def destroy(self, *, db=None):
        return await remove(self, db, hard=True)

    async def restore(self, *, db=None):
        state = getattr(self, "_record_state", None)
        if state is None:
            return False
        database = database_for(state, db)
        async with write_operation(database):
            affected = await set_deleted(self, False, db=database)
            if affected and hooks.has_persistence_hooks:
                hooks.schedule_completion(database, self)
            return affected

    cls._record_from_row = from_row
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
    cls.create = create
    cls.update = update
    cls.save = save
    cls.delete = delete
    if soft_delete:
        cls.destroy = destroy
        cls.restore = restore
        cls.with_deleted = WithDeleted()
    cls.persisted = persisted
    cls.changed = changed
    cls.changes = changes
    cls.discard_changes = discard_changes
    cls.refresh = refresh
    register_model(cls)
    return cls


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
            field = via or relationship_field(target, type(self))
            value = field_value(self, field)
            if value is None:
                return None
            database = database_for(getattr(self, "_record_state", None), db)
            return await target.find(value, db=database)

        fetch._record_relationship = True
        return fetch

    return decorate if method is None else decorate(method)
