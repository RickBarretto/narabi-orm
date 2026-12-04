"""Apply enum lookup data as part of a structural migration.

Keep enum meaning stable during migration. Lookup edits preserve IDs when
values change, validate duplicate values, and keep retired IDs reserved.
Reordering members must never silently reinterpret existing rows.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..database import Database
    from .diff import Change
    from .schema import Schema, Table

from ..database import identifier
from .errors import MigrationError


def _validate_lookup_row(key: object, name: object, value: object) -> None:
    """Validate the persisted types for a single enum lookup row.

    Examples
    --------

        >>> _validate_lookup_row(-1, "READY", "ready")
        Traceback (most recent call last):
        ...
        ValueError: Enum lookup IDs must be nonnegative 32-bit integers
    """
    if type(key) is not int or not 0 <= key < 2**31:
        raise ValueError("Enum lookup IDs must be nonnegative 32-bit integers")
    if not isinstance(name, str) or not name.isidentifier():
        raise ValueError("Invalid enum member name")
    if (type(value) not in (int, str) or (isinstance(value, str) and "\0" in value)
            or (isinstance(value, int) and not -(2**31) <= value < 2**31)):
        raise ValueError("Expected a text or 32-bit integer enum value")


def lookup_rows(mapping: Mapping[int, tuple[str, int | str]]) -> tuple[tuple[int, str, int | str], ...]:
    updated = []
    names = set()
    values = set()
    for key, (name, value) in mapping.items():
        _validate_lookup_row(key, name, value)
        if name in names:
            raise ValueError(f"Duplicate enum member name {name}")
        if value in values:
            raise ValueError(f"{name}: duplicate enum value {value!r}")
        names.add(name)
        values.add(value)
        updated.append((key, name, value))
    return tuple(sorted(updated))


def _temporary_rows(
    keys: Iterable[int], names: set[str], values: set[int | str], *, integer: bool,
) -> Iterator[tuple[str, int | str, int]]:
    """Stage modified rows without dropping their unique constraints.

    Examples
    --------

        >>> list(_temporary_rows([1], {"__narabi_enum_1"}, {"0"}, integer=False))
        [('__narabi_enum_1_', '1', 1)]
    """
    candidate = -(2**31) if integer else 0
    for key in keys:
        temp_name = f"__narabi_enum_{key}"
        while temp_name in names:
            temp_name += "_"
        names.add(temp_name)
        while (candidate if integer else str(candidate)) in values:
            candidate += 1
        if integer and candidate >= 2**31:
            raise MigrationError("No temporary integer value is available for the enum edit")
        value = candidate if integer else str(candidate)
        candidate += 1
        yield temp_name, value, key


async def apply_lookup(database: Database, before: Table | None, after: Table | None) -> None:
    if after is None or after.lookup is None or (before and before.lookup == after.lookup):
        return
    old = {key: (name, value) for key, name, value in before.lookup or ()} if before else {}
    new = {key: (name, value) for key, name, value in after.lookup}
    changed = sorted(key for key in old.keys() & new.keys() if old[key] != new[key])
    table = identifier(after.name)
    bind = database.placeholder
    update = f"UPDATE {table} SET name = {bind}, value = {bind} WHERE id = {bind}"
    names = {name for name, _ in (*old.values(), *new.values())}
    values = {value for _, value in (*old.values(), *new.values())}
    integer = next(column for column in after.columns if column.name == "value").kind == "integer"

    for row in _temporary_rows(changed, names, values, integer=integer):
        await database.execute(update, row)
    for key in sorted(old.keys() - new.keys()):
        await database.execute(f"DELETE FROM {table} WHERE id = {bind}", (key,))
    for key in changed:
        await database.execute(update, (*new[key], key))
    await _insert_lookup_rows(database, table, ((key, *new[key]) for key in sorted(new.keys() - old.keys())))


async def _insert_lookup_rows(database: Database, table: str, rows: Iterable[tuple[int, str, int | str]]) -> None:
    """Bind each new lookup row in ID order.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> from types import SimpleNamespace
        >>> db = SimpleNamespace(placeholder="?", execute=AsyncMock())
        >>> run(_insert_lookup_rows(db, '"statuses"', [(1, "READY", "ready")]))
        >>> db.execute.await_args.args[1]
        (1, 'READY', 'ready')
    """
    bind = database.placeholder
    sql = f"INSERT INTO {table} (id, name, value) VALUES ({bind}, {bind}, {bind})"
    for row in rows:
        await database.execute(sql, row)


async def lookup_drift(database: Database, schema: Schema) -> tuple[Change, ...]:
    from .diff import Change

    changes = []
    for table in schema.tables:
        if table.lookup is None:
            continue
        rows = await database.execute(
            f"SELECT id, name, value FROM {identifier(table.name)} ORDER BY id", fetch=True,
        )
        if tuple(rows) != table.lookup:
            changes.append(Change("change_lookup", table.name))
    return tuple(changes)
