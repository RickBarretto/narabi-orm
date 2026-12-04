"""Storage operations for tables with logical deletion."""

import attrs

from ..database import database_for, identifier
from ..query.relation import Relation
from ..relations.references import clear_relationship_cache
from .lifecycle import assign_fields
from .optimistic import VERSION, StaleRecordError, version_column, write_target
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
    values = _deletion_values(model, deleted)
    condition, target = write_target(model, state, database)
    version = version_column(model)
    if await _unchanged_delete(model, state, database, (condition, target), (version, deleted)):
        return False
    affected = await _write_deleted(model, database, values, (condition, target), (version, deleted))
    if not _apply_delete_result(model, values, affected, version):
        return False
    _schedule_restore(instance, database, state, values)
    return True


def _deletion_values(model, deleted):
    now = utc_now()
    values = {DELETED_AT: now if deleted else None}
    if "updated_at" in model._record_managed_fields:
        values["updated_at"] = now
    return values


async def _unchanged_delete(model, state, database, match, mode):
    condition, target = match
    version, deleted = mode
    if version is None or (state.original[DELETED_AT] is not None) != deleted:
        return False
    await _check_existing(model, database, condition, target)
    return True


def _apply_delete_result(model, values, affected, version):
    if not affected:
        if version is not None:
            raise StaleRecordError(model)
        return False
    if version is not None:
        values[VERSION] = affected[0][0]
    return True


async def _check_existing(model, database, condition, target):
    rows = await database.execute(
        f"SELECT 1 FROM {model._record_table} WHERE {condition}", target, fetch=True,
    )
    if not rows:
        raise StaleRecordError(model)


async def _write_deleted(model, database, values, match, mode):
    condition, target = match
    version, deleted = mode
    placeholder = database.placeholder
    assignments = ", ".join(
        f"{identifier(model._record_columns[name])} = {placeholder}" for name in values
    )
    returning = ""
    if version is not None:
        assignments += f", {version} = {version} + 1"
        returning = f" RETURNING {version}"
    deleted_column = identifier(model._record_columns[DELETED_AT])
    visibility = f"{deleted_column} IS NULL" if deleted else f"{deleted_column} IS NOT NULL"
    params = tuple(encode_datetime(value, database.backend) for value in values.values())
    return await database.execute(
        f"UPDATE {model._record_table} SET {assignments} "
        f"WHERE {condition} AND {visibility}{returning}",
        (*params, *target), fetch=version is not None,
    )

def _schedule_restore(instance, database, state, values):
    previous = {name: getattr(instance, name) for name in values}

    def restore():
        assign_fields(instance, previous)
        instance._record_state = state
        clear_relationship_cache(instance)

    database._on_rollback(restore)
    assign_fields(instance, values)
    instance._record_state = attrs.evolve(state, original={**state.original, **values})
    clear_relationship_cache(instance)
