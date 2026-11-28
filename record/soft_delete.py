"""Storage operations for tables with logical deletion."""

import attrs

from .database import database_for, identifier
from .references import clear_relationship_cache
from .relation import Relation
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
    primary = identifier(model._record_columns[model._record_key])
    deleted_column = identifier(model._record_columns[DELETED_AT])
    condition = f"{deleted_column} IS NULL" if deleted else f"{deleted_column} IS NOT NULL"
    params = tuple(encode_datetime(value, database.backend) for value in values.values())
    affected = await database.execute(
        f"UPDATE {model._record_table} SET {assignments} "
        f"WHERE {primary} = {placeholder} AND {condition}",
        (*params, state.key),
    )
    if not affected:
        return False

    previous = {name: getattr(instance, name) for name in values}

    def restore():
        for name, value in previous.items():
            setattr(instance, name, value)
        instance._record_state = state
        clear_relationship_cache(instance)

    database._on_rollback(restore)
    for name, value in values.items():
        setattr(instance, name, value)
    instance._record_state = attrs.evolve(state, original={**state.original, **values})
    clear_relationship_cache(instance)
    return True
