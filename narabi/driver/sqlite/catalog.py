"""Inspect model inference facts from the SQLite catalog."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...core.migrations.catalog import CatalogColumn, CatalogTable
from ...core.migrations.schema import HISTORY_TABLE
from .._optional import load_driver
from .drift import _checks, _sql_tokens

if TYPE_CHECKING:
    from ...core._sql import SQLBindings
    from ...core.database import Database

type CatalogRead = Callable[[str, tuple[object, ...]], Awaitable[list[tuple[Any, ...]]]]


def _sqlite_kind(declared: str) -> str | None:
    declared = re.sub(r"\s*\([0-9, ]+\)$", "", declared.upper()).strip()
    if declared in {"INTEGER", "INT", "BIGINT", "SMALLINT", "TINYINT", "MEDIUMINT", "INT2", "INT8"}:
        return "int"
    if declared in {"TEXT", "VARCHAR", "CHAR", "CHARACTER", "VARYING CHARACTER", "NCHAR", "NVARCHAR", "CLOB"}:
        return "str"
    if declared in {"BOOLEAN", "BOOL"}:
        return "bool"
    if declared in {"REAL", "FLOAT", "DOUBLE", "DOUBLE PRECISION"}:
        return "float"
    return None


async def _sqlite_indexes(read: CatalogRead, indexes: Iterable[tuple[Any, ...]]) -> tuple[set[str], list[str]]:
    """Report single-column uniqueness and indexes that remain database-only.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> read = AsyncMock(return_value=[("title", "BINARY")])
        >>> run(_sqlite_indexes(read, [("unique_title", True, "u", False)]))
        ({'title'}, [])
    """
    unique = set()
    notes = []
    for index, is_unique, origin, partial in indexes:
        if origin == "pk":
            continue
        fields = await read('SELECT name, coll FROM pragma_index_xinfo(?) WHERE "key" ORDER BY seqno', (index,))
        if is_unique and not partial and len(fields) == 1 and fields[0][0] and fields[0][1].upper() == "BINARY":
            unique.add(fields[0][0])
            if origin == "u":
                continue
        notes.append(f"index {index!r} stays in the database")
    return unique, notes


async def _sqlite_catalog(read: CatalogRead) -> list[CatalogTable]:
    result = []
    tables = await read(
        'SELECT l.name, l.type, l.wr, s.sql FROM pragma_table_list AS l '
        'JOIN sqlite_schema AS s ON s.name = l.name AND s.type = \'table\' '
        'WHERE l.schema = \'main\' AND l.type <> \'shadow\' AND l.name NOT GLOB \'sqlite_*\' '
        'AND lower(l.name) <> ? ORDER BY l.name', (HISTORY_TABLE,),
    )
    for name, kind, without_rowid, sql in tables:
        if kind != "table":
            result.append(CatalogTable(name, (), (), frozenset(), (), (), unsupported=True))
            continue
        result.append(await _catalog_table(read, name, without_rowid, sql))
    return result


async def _catalog_table(read: CatalogRead, name: str, without_rowid: bool, sql: str) -> CatalogTable:
    """Inspect the columns and constraints of an ordinary SQLite table.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> read = AsyncMock(side_effect=[[("id", "INTEGER", False, None, 1, 0)], [], []])
        >>> table = run(_catalog_table(read, "items", False, "CREATE TABLE items (id INTEGER PRIMARY KEY)"))
        >>> table.name, table.columns[0].automatic
        ('items', True)
    """
    fields = await read(
        'SELECT name, type, "notnull", dflt_value, pk, hidden FROM pragma_table_xinfo(?) ORDER BY cid',
        (name,),
    )
    indexes = await read('SELECT name, "unique", origin, partial FROM pragma_index_list(?) ORDER BY name', (name,))
    primary = tuple(field[0] for field in sorted(fields, key=lambda field: field[4]) if field[4])
    has_pk_index = any(origin == "pk" for _, _, origin, _ in indexes)
    columns = []
    for column, declared, not_null, default, key, hidden in fields:
        automatic = bool(key and len(primary) == 1 and declared.upper() == "INTEGER"
                         and not without_rowid and not has_pk_index)
        columns.append(CatalogColumn(
            column, _sqlite_kind(declared), not (not_null or automatic or (key and without_rowid)),
            automatic, default is not None, bool(hidden),
        ))
    unique, notes = await _sqlite_indexes(read, indexes)
    if _checks(sql, _sql_tokens(sql)):
        notes.append("CHECK constraints stay in the database")

    foreign = await read('SELECT id, "table", "from", "to" FROM pragma_foreign_key_list(?)', (name,))
    groups = {}
    for number, target, field, column in foreign:
        groups.setdefault(number, []).append((field, target, column))
    references = [group[0] for group in groups.values() if len(group) == 1]
    notes.extend("composite foreign key stays as scalar fields" for group in groups.values() if len(group) != 1)
    return CatalogTable(name, tuple(columns), primary, frozenset(unique), tuple(references), tuple(notes))


async def inspect_catalog(database: Database) -> list[CatalogTable]:
    """Read an existing SQLite file through a read-only connection.

    Examples
    --------

        >>> from asyncio import run
        >>> from narabi import Database
        >>> run(inspect_catalog(Database("sqlite", ":memory:")))
        Traceback (most recent call last):
        ...
        ValueError: Schema inference requires an existing SQLite database file
    """
    """Inspect one read-only SQLite snapshot without applying application settings."""
    path = Path(database.database)
    if str(path) == ":memory:" or not path.is_file():
        raise ValueError("Schema inference requires an existing SQLite database file")
    driver = load_driver("aiosqlite", "sqlite")
    async with driver.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        async with connection.execute("BEGIN"):
            pass

        async def read(sql: str, params: SQLBindings=()) -> list[tuple[Any, ...]]:
            async with connection.execute(sql, params) as cursor:
                return await cursor.fetchall()

        return await _sqlite_catalog(read)
