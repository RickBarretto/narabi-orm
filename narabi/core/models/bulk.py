"""Batch validated table rows into atomic INSERT and UPSERT statements."""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import chain

from ..database import database_for, identifier
from .enums import bind_enum
from .optimistic import VERSION, version_column
from .soft_delete import DELETED_AT
from .timestamps import encode_datetime, utc_now


def physical_values(model, fields, database):
    values = {}
    for name, value in fields.items():
        if mapping := model._record_value_fields.get(name):
            values.update(mapping.unpack(value, database.backend))
        else:
            values[name] = (
                encode_datetime(value, database.backend) if name in model._record_managed_fields
                else bind_enum(model, name, value)
            )
    return values


@dataclass(frozen=True)
class Upsert:
    conflict: tuple[str, ...]
    update: tuple[str, ...]


def _upsert_fields(model, value, label):
    """Validate logical field names for a bulk conflict or update clause.

    >>> from narabi import Primary, table
    >>> @table
    ... class Book:
    ...     id: Primary[int]
    >>> _upsert_fields(Book, "id", "conflict")
    ('id',)
    """
    try:
        names = (value,) if isinstance(value, str) else tuple(value)
    except TypeError as error:
        raise TypeError(f"{label} must be a field name or iterable of field names") from error
    if not names or any(not isinstance(name, str) for name in names):
        raise ValueError(f"{label} requires one or more field names")
    if len(names) != len(set(names)):
        raise ValueError(f"{label} contains duplicate fields")
    invalid = next((name for name in names
                    if name not in model._record_fields or name in model._record_managed_fields), None)
    if invalid is not None:
        raise ValueError(f"Invalid {label} field: {invalid!r}")
    return names

def upsert_columns(model, conflict, update):
    keys = _upsert_fields(model, conflict, "conflict")
    changes = _upsert_fields(model, update, "update")
    if model._record_key in changes:
        raise ValueError("The primary key cannot be an update field")
    if set(keys).intersection(changes):
        raise ValueError("Update fields must be distinct from conflict fields")

    def expand(names):
        return tuple(
            path for name in names
            for path in (model._record_value_fields[name].paths if name in model._record_value_fields else (name,))
        )

    if "updated_at" in model._record_managed_fields:
        changes += ("updated_at",)
    return Upsert(expand(keys), expand(changes))


def _bulk_insert_sql(model, upsert):
    """Build the insert prefix and optional SQL conflict clause.

    >>> from narabi import Primary, table
    >>> @table(name="books")
    ... class Book:
    ...     id: Primary[int]
    >>> _bulk_insert_sql(Book, None)
    ('INSERT INTO "books"', '')
    """
    columns = model._record_columns
    suffix = ""
    insert_into = f"INSERT INTO {model._record_table}"
    if upsert is not None:
        target = ", ".join(identifier(columns[path]) for path in upsert.conflict)
        updates = [identifier(columns[path]) for path in upsert.update]
        assignments = [f"{column} = excluded.{column}" for column in updates]
        if (version := version_column(model)) is not None:
            assignments.append(f'{version} = "_narabi_bulk_target".{version} + 1')
        suffix = f" ON CONFLICT ({target}) DO UPDATE SET {', '.join(assignments)}"
        insert_into += ' AS "_narabi_bulk_target"'
    return insert_into, suffix


async def _bind_bulk_row(model, row, validate, database, now):
    """Validate one mapping and convert its fields to database values.

    >>> from asyncio import run
    >>> from narabi import Database, Primary, table
    >>> @table
    ... class Book:
    ...     id: Primary[int]
    >>> async def validate(book):
    ...     return {"id": book.id}
    >>> db = Database("sqlite", ":memory:")
    >>> run(_bind_bulk_row(Book, {"id": 1}, validate, db, None))
    {'id': 1}
    """
    automatic = model._record_automatic_key
    managed = model._record_managed_fields
    if not isinstance(row, Mapping):
        raise TypeError("Bulk rows must be mappings of constructor arguments")
    values = await validate(model(**row))
    if automatic is not None and values[automatic] is None:
        del values[automatic]
    for name in managed:
        if name != VERSION:
            values[name] = None if name == DELETED_AT else now
    bound = physical_values(model, values, database)
    return bound


def _register_conflict_key(upsert, bound, seen):
    """Track complete input conflict keys and reject duplicates.

    >>> seen = set()
    >>> upsert = Upsert(("id",), ("name",))
    >>> _register_conflict_key(upsert, {"id": 1}, seen)
    >>> seen
    {(1,)}
    """
    if all(path in bound for path in upsert.conflict):
        key = tuple(bound[path] for path in upsert.conflict)
        if key in seen:
            raise ValueError("Duplicate input conflict key")
        seen.add(key)


async def bulk_write(model, rows, validate, *, db=None, upsert=None):
    source = iter(rows)
    sentinel = object()
    first = next(source, sentinel)
    if first is sentinel:
        return 0
    database = database_for(None, db)
    columns = model._record_columns
    now = utc_now() if "updated_at" in model._record_managed_fields else None
    insert_into, suffix = _bulk_insert_sql(model, upsert)

    async def flush(shape, batch):
        if not shape:
            return await database.execute(f"{insert_into} DEFAULT VALUES")
        names = ", ".join(identifier(columns[path]) for path in shape)
        row_sql = "(" + ", ".join([database.placeholder] * len(shape)) + ")"
        bindings = tuple(value for row in batch for value in row)
        values_sql = ", ".join([row_sql] * len(batch))
        return await database.execute(
            f"{insert_into} ({names}) VALUES {values_sql}{suffix}", bindings,
        )

    affected = 0
    shape = ()
    batch = []
    seen = set()
    parameter_limit = database._driver.parameter_limit
    async with database.transaction():
        for row in chain((first,), source):
            bound = await _bind_bulk_row(model, row, validate, database, now)
            if upsert is not None:
                _register_conflict_key(upsert, bound, seen)
            row_shape = tuple(bound)
            capacity = min(500, max(1, parameter_limit // len(row_shape))) if row_shape else 1
            if batch and (row_shape != shape or len(batch) >= capacity):
                affected += await flush(shape, batch)
                batch.clear()
            shape = row_shape
            batch.append(tuple(bound.values()))
        if batch:
            affected += await flush(shape, batch)
    return affected
