"""Storage operations for tables with logical deletion."""

import attrs

from ..database import database_for, identifier
from .lifecycle import assign_fields
from .optimistic import VERSION, StaleRecordError, version_column, write_target
from ..relations.references import clear_relationship_cache
from ..query.relation import Relation
from .timestamps import encode_datetime, utc_now


DELETED_AT = "deleted_at"


class WithDeleted:
    def __get__(self, instance, owner):
        return Relation(owner).with_deleted


async def set_deleted(instance, deleted: bool, *, db=None) -> bool:
    """Change the stored deletion state while preserving pending field edits."""
    state = getattr(instance, "_record_state", None)
    if state is None:
        return False

    database = database_for(state, db)
    model = type(instance)
    placeholder = database.placeholder
    now = utc_now()
    values = {DELETED_AT: now if deleted else None}
    if "updated_at" in model._record_managed_fields:
        values["updated_at"] = now
    assignments = ", ".join(
        f"{identifier(model._record_columns[name])} = {placeholder}" for name in values
    )
    condition, target = write_target(model, state, database)
    version = version_column(model)
    if version is not None and (state.original[DELETED_AT] is not None) == deleted:
        rows = await database.execute(
            f"SELECT 1 FROM {model._record_table} WHERE {condition}", target, fetch=True,
        )
        if not rows:
            raise StaleRecordError(model)
        return False
    returning = ""
    if version is not None:
        assignments += f", {version} = {version} + 1"
        returning = f" RETURNING {version}"
    deleted_column = identifier(model._record_columns[DELETED_AT])
    visibility = f"{deleted_column} IS NULL" if deleted else f"{deleted_column} IS NOT NULL"
    params = tuple(encode_datetime(value, database.backend) for value in values.values())
    affected = await database.execute(
        f"UPDATE {model._record_table} SET {assignments} "
        f"WHERE {condition} AND {visibility}{returning}",
        (*params, *target), fetch=version is not None,
    )
    if not affected:
        if version is not None:
            raise StaleRecordError(model)
        return False
    if version is not None:
        values[VERSION] = affected[0][0]

    previous = {name: getattr(instance, name) for name in values}

    def restore():
        assign_fields(instance, previous)
        instance._record_state = state
        clear_relationship_cache(instance)

    database._on_rollback(restore)
    assign_fields(instance, values)
    instance._record_state = attrs.evolve(state, original={**state.original, **values})
    clear_relationship_cache(instance)
    return True
