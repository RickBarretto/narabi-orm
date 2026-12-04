"""Storage operations for tables with logical deletion.

Record deletion without removing the stored row. A table can later restore
that row while ordinary queries continue to apply the deletion filter.
Instance operations must preserve unrelated pending field edits.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import attrs

from ..database import database_for, identifier
from ..query.relation import Relation
from ..relations.references import clear_relationship_cache
from .lifecycle import assign_fields
from .optimistic import VERSION, StaleRecordError, version_column, write_target
from .timestamps import encode_datetime, utc_now

if TYPE_CHECKING:
    from ..database import Database
    from .state import PersistenceState
type _Match = tuple[str, tuple[object, ...]]
type _DeleteMode = tuple[str | None, bool]

DELETED_AT = "deleted_at"


class WithDeleted:
    def __get__[T](self, instance: object, owner: type[T]) -> Relation[T]:
        return Relation(owner).with_deleted


async def set_deleted(instance: Any, deleted: bool, *, db: Database | None=None) -> bool:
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


def _deletion_values(model: Any, deleted: bool) -> dict[str, object]:
    """Build managed values for deletion or restoration.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _deletion_values(SimpleNamespace(_record_managed_fields=()), False)
        {'deleted_at': None}
    """
    now = utc_now()
    values = {DELETED_AT: now if deleted else None}
    if "updated_at" in model._record_managed_fields:
        values["updated_at"] = now
    return values


async def _unchanged_delete(model: Any, state: PersistenceState, database: Database, match: _Match, mode: _DeleteMode) -> bool:
    """Check whether a versioned row already has the desired visibility.

    Examples
    --------

        >>> from asyncio import run
        >>> run(_unchanged_delete(None, None, None, (None, ()), (None, False)))
        False
    """
    condition, target = match
    version, deleted = mode
    if version is None or (state.original[DELETED_AT] is not None) != deleted:
        return False
    await _check_existing(model, database, condition, target)
    return True


def _apply_delete_result(model: Any, values: dict[str, object], affected: Any, version: str | None) -> bool:
    """Apply a returned row version if a deletion affected a row.

    Examples
    --------

        >>> values = {}
        >>> assert _apply_delete_result(object, values, [(3,)], "version")
        >>> values[VERSION]
        3
    """
    if not affected:
        if version is not None:
            raise StaleRecordError(model)
        return False
    if version is not None:
        values[VERSION] = affected[0][0]
    return True


async def _check_existing(model: Any, database: Database, condition: str, target: tuple[object, ...]) -> None:
    """Check that the versioned row still exists.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> database = SimpleNamespace(execute=AsyncMock(return_value=[(1,)]))
        >>> run(_check_existing(SimpleNamespace(_record_table="books"), database, "id = ?", (1,))) is None
        True
    """
    rows = await database.execute(
        f"SELECT 1 FROM {model._record_table} WHERE {condition}", target, fetch=True,
    )
    if not rows:
        raise StaleRecordError(model)


async def _write_deleted(model: Any, database: Database, values: Mapping[str, object], match: _Match, mode: _DeleteMode) -> Any:
    """Update only rows whose visibility differs from the requested state.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> database = SimpleNamespace(placeholder="?", backend="sqlite", execute=AsyncMock(return_value=[]))
        >>> model = SimpleNamespace(_record_columns={DELETED_AT: DELETED_AT}, _record_table="books")
        >>> assert run(_write_deleted(model, database, {DELETED_AT: None}, ("id = ?", (1,)), (None, False))) == []
        >>> assert "IS NOT NULL" in database.execute.await_args.args[0]
    """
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

def _schedule_restore(instance: Any, database: Database, state: PersistenceState, values: Mapping[str, object]) -> None:
    """Restore prior field values and snapshot if the transaction rolls back.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> from unittest.mock import Mock
        >>> from .state import PersistenceState
        >>> instance = SimpleNamespace(deleted_at=None)
        >>> database = SimpleNamespace(_on_rollback=Mock())
        >>> state = PersistenceState(database, 1, {DELETED_AT: None})
        >>> _schedule_restore(instance, database, state, {DELETED_AT: "deleted"})
        >>> instance._record_state.original[DELETED_AT]
        'deleted'
    """
    previous = {name: getattr(instance, name) for name in values}

    def restore() -> None:
        """Reinstate the values that preceded the deletion update.

        Examples
        --------

            >>> from types import SimpleNamespace
            >>> from unittest.mock import Mock
            >>> from .state import PersistenceState
            >>> instance = SimpleNamespace(deleted_at=None)
            >>> database = SimpleNamespace(_on_rollback=Mock())
            >>> state = PersistenceState(database, 1, {DELETED_AT: None})
            >>> _schedule_restore(instance, database, state, {DELETED_AT: "deleted"})
            >>> database._on_rollback.call_args.args[0]()
            >>> assert instance.deleted_at is None and instance._record_state is state
        """
        assign_fields(instance, previous)
        instance._record_state = state
        clear_relationship_cache(instance)

    database._on_rollback(restore)
    assign_fields(instance, values)
    instance._record_state = attrs.evolve(state, original={**state.original, **values})
    clear_relationship_cache(instance)
