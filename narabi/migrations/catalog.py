"""Read the live catalog facts needed for model inference."""

import re
from dataclasses import dataclass
from pathlib import Path

from ..database import _load_driver
from .postgresql import _COLUMNS, _CONSTRAINTS, _INDEXES, _TABLES
from .sqlite import HISTORY_TABLE, _checks, _sql_tokens


@dataclass(frozen=True)
class CatalogColumn:
    name: str
    kind: str | None
    nullable: bool
    automatic: bool = False
    default: bool = False
    generated: bool = False


@dataclass(frozen=True)
class CatalogTable:
    name: str
    columns: tuple[CatalogColumn, ...]
    primary: tuple[str, ...]
    unique: frozenset[str]
    references: tuple[tuple[str, str, str | None], ...]
    notes: tuple[str, ...]
    unsupported: bool = False


def _sqlite_kind(declared):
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


async def _sqlite_indexes(read, indexes):
    """Report single-column uniqueness and indexes that remain database-only.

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


async def _sqlite_catalog(read):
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
        references = []
        for group in groups.values():
            if len(group) == 1:
                references.extend(group)
            else:
                notes.append("composite foreign key stays as scalar fields")
        result.append(CatalogTable(name, tuple(columns), primary, frozenset(unique), tuple(references), tuple(notes)))
    return result


_POSTGRES_KINDS = {
    "smallint": "int", "integer": "int", "bigint": "int",
    "text": "str", "character varying": "str", "character": "str",
    "boolean": "bool", "real": "float", "double precision": "float",
    "timestamp with time zone": "datetime",
}


def _postgres_constraints(constraints):
    """Read primary keys, single-column uniqueness, and supported foreign keys.

    >>> _postgres_constraints([("books_pkey", "p", ["id"], True, None, [])])
    (('id',), set(), [], [])
    """
    primary = ()
    unique = set()
    references = []
    notes = []
    for constraint in constraints:
        _, key, fields, same_schema, target, targets, *_ = constraint
        if key == "p":
            primary = tuple(fields)
        elif key == "u" and len(fields) == 1:
            unique.add(fields[0])
        elif key == "f" and same_schema and len(fields) == len(targets) == 1:
            references.append((fields[0], target, targets[0]))
        elif key != "n":
            notes.append("CHECK constraint stays in the database" if key == "c"
                         else f"constraint {constraint[0]!r} stays in the database")
    return primary, unique, references, notes


async def _postgres_catalog(db):
    async def read(sql, params=()):
        return await db.execute(sql, params, fetch=True)

    result = []
    for name, kind, persistence, inherited in await read(_TABLES, (HISTORY_TABLE,)):
        if kind != "r" or persistence != "p" or inherited:
            result.append(CatalogTable(name, (), (), frozenset(), (), (), unsupported=True))
            continue

        primary, unique, references, notes = _postgres_constraints(await read(_CONSTRAINTS, (name,)))

        columns = []
        for column, declared, not_null, identity, default, generated, *_ in await read(_COLUMNS, (name,)):
            sql_type = re.sub(r"\([0-9]+\)", "", declared)
            python_type = _POSTGRES_KINDS.get(sql_type)
            automatic = bool(identity)
            if primary == (column,) and python_type == "int" and default and default.startswith("nextval("):
                rows = await read(
                    "SELECT pg_catalog.pg_get_serial_sequence("
                    "pg_catalog.quote_ident(pg_catalog.current_schema()) || '.' || pg_catalog.quote_ident(%s), %s)",
                    (name, column),
                )
                automatic = rows[0][0] is not None
            columns.append(CatalogColumn(
                column, python_type, not not_null, automatic, default is not None, bool(generated),
            ))
        for index in await read(_INDEXES, (name,)):
            if not index[8]:
                notes.append(f"index {index[0]!r} stays in the database")
        result.append(CatalogTable(name, tuple(columns), primary, frozenset(unique), tuple(references), tuple(notes)))
    return result


async def inspect_catalog(database):
    """Inspect one snapshot without applying application connection settings."""
    if database.backend == "postgresql":
        async with database.transaction():
            await database.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return await _postgres_catalog(database)

    path = Path(database.database)
    if str(path) == ":memory:" or not path.is_file():
        raise ValueError("Schema inference requires an existing SQLite database file")
    driver = _load_driver("aiosqlite", "sqlite")
    async with driver.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        async with connection.execute("BEGIN"):
            pass

        async def read(sql, params=()):
            async with connection.execute(sql, params) as cursor:
                return await cursor.fetchall()

        return await _sqlite_catalog(read)
