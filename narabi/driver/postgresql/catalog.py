"""Read the PostgreSQL catalog."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Iterable
from typing import TYPE_CHECKING, Any

from ...core.migrations.catalog import CatalogColumn, CatalogTable
from ...core.migrations.schema import HISTORY_TABLE

if TYPE_CHECKING:
    from ...core._sql import SQLBindings
    from ...core.database import Database

type CatalogRead = Callable[[str, tuple[object, ...]], Awaitable[list[tuple[Any, ...]]]]

_TABLES = """
SELECT relation.relname, relation.relkind, relation.relpersistence,
       EXISTS (SELECT 1 FROM pg_catalog.pg_inherits WHERE inhrelid = relation.oid)
FROM pg_catalog.pg_class AS relation
JOIN pg_catalog.pg_namespace AS namespace ON namespace.oid = relation.relnamespace
WHERE namespace.nspname = pg_catalog.current_schema()
  AND relation.relkind IN ('r', 'p', 'f')
  AND relation.relname <> %s
ORDER BY relation.relname
"""
_COLUMNS = """
SELECT attribute.attname, pg_catalog.format_type(attribute.atttypid, attribute.atttypmod),
       attribute.attnotnull, attribute.attidentity,
       pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid),
       attribute.attgenerated, attribute.attcollation = kind.typcollation,
       EXISTS (
           SELECT 1
           FROM pg_catalog.pg_depend AS dependency
           JOIN pg_catalog.pg_sequence AS sequence ON sequence.seqrelid = dependency.objid
           WHERE dependency.classid = 'pg_catalog.pg_class'::pg_catalog.regclass
             AND dependency.refclassid = 'pg_catalog.pg_class'::pg_catalog.regclass
             AND dependency.refobjid = relation.oid AND dependency.refobjsubid = attribute.attnum
             AND dependency.deptype = 'i'
             AND sequence.seqstart = 1 AND sequence.seqincrement = 1 AND sequence.seqmin = 1
             AND sequence.seqmax = 2147483647 AND sequence.seqcache = 1 AND NOT sequence.seqcycle
       )
FROM pg_catalog.pg_class AS relation
JOIN pg_catalog.pg_namespace AS namespace ON namespace.oid = relation.relnamespace
JOIN pg_catalog.pg_attribute AS attribute ON attribute.attrelid = relation.oid
JOIN pg_catalog.pg_type AS kind ON kind.oid = attribute.atttypid
LEFT JOIN pg_catalog.pg_attrdef AS default_value
       ON default_value.adrelid = relation.oid AND default_value.adnum = attribute.attnum
WHERE namespace.nspname = pg_catalog.current_schema() AND relation.relname = %s
  AND attribute.attnum > 0 AND NOT attribute.attisdropped
ORDER BY attribute.attnum
"""
_CONSTRAINTS = """
SELECT con.conname, con.contype,
       ARRAY(
           SELECT attribute.attname::text
           FROM pg_catalog.unnest(con.conkey) WITH ORDINALITY AS key(number, position)
           JOIN pg_catalog.pg_attribute AS attribute
             ON attribute.attrelid = relation.oid AND attribute.attnum = key.number
           ORDER BY key.position
       ),
       target_namespace.nspname = namespace.nspname, target.relname,
       ARRAY(
           SELECT attribute.attname::text
           FROM pg_catalog.unnest(con.confkey) WITH ORDINALITY AS key(number, position)
           JOIN pg_catalog.pg_attribute AS attribute
             ON attribute.attrelid = target.oid AND attribute.attnum = key.number
           ORDER BY key.position
       ),
       pg_catalog.pg_get_expr(con.conbin, relation.oid),
       con.condeferrable, con.convalidated, con.coninhcount, con.connoinherit,
       con.confupdtype, con.confdeltype, con.confmatchtype
FROM pg_catalog.pg_constraint AS con
JOIN pg_catalog.pg_class AS relation ON relation.oid = con.conrelid
JOIN pg_catalog.pg_namespace AS namespace ON namespace.oid = relation.relnamespace
LEFT JOIN pg_catalog.pg_class AS target ON target.oid = con.confrelid
LEFT JOIN pg_catalog.pg_namespace AS target_namespace ON target_namespace.oid = target.relnamespace
WHERE namespace.nspname = pg_catalog.current_schema() AND relation.relname = %s
ORDER BY con.conname
"""
_INDEXES = """
SELECT idx.relname, info.indisunique, method.amname, info.indisvalid AND info.indisready,
       info.indpred IS NOT NULL, info.indexprs IS NOT NULL,
       info.indnatts <> info.indnkeyatts,
       COALESCE((pg_catalog.to_jsonb(info)->>'indnullsnotdistinct')::boolean, false),
       EXISTS (
           SELECT 1
           FROM pg_catalog.pg_constraint AS con
           WHERE con.conindid = idx.oid AND con.conrelid = relation.oid
             AND con.contype IN ('p', 'u')
       ),
       ARRAY(
           SELECT attribute.attname::text
           FROM pg_catalog.unnest(info.indkey::smallint[]) WITH ORDINALITY AS key(number, position)
           LEFT JOIN pg_catalog.pg_attribute AS attribute
             ON attribute.attrelid = relation.oid AND attribute.attnum = key.number
           ORDER BY key.position
       ),
       EXISTS (
           SELECT 1
           FROM ROWS FROM (
               pg_catalog.unnest(info.indkey::smallint[]),
               pg_catalog.unnest(info.indclass::oid[]),
               pg_catalog.unnest(info.indcollation::oid[]),
               pg_catalog.unnest(info.indoption::smallint[])
           ) AS key(number, opclass_oid, collation_oid, option_flags)
           JOIN pg_catalog.pg_attribute AS attribute
             ON attribute.attrelid = relation.oid AND attribute.attnum = key.number
           JOIN pg_catalog.pg_opclass AS opclass ON opclass.oid = key.opclass_oid
           WHERE key.option_flags <> 0 OR NOT opclass.opcdefault
             OR key.collation_oid <> attribute.attcollation
       )
FROM pg_catalog.pg_index AS info
JOIN pg_catalog.pg_class AS relation ON relation.oid = info.indrelid
JOIN pg_catalog.pg_namespace AS namespace ON namespace.oid = relation.relnamespace
JOIN pg_catalog.pg_class AS idx ON idx.oid = info.indexrelid
JOIN pg_catalog.pg_am AS method ON method.oid = idx.relam
WHERE namespace.nspname = pg_catalog.current_schema() AND relation.relname = %s
ORDER BY idx.relname
"""


_POSTGRES_KINDS = {
    "smallint": "int", "integer": "int", "bigint": "int",
    "text": "str", "character varying": "str", "character": "str",
    "boolean": "bool", "real": "float", "double precision": "float",
    "timestamp with time zone": "datetime",
}


def _postgres_constraints(constraints: Iterable[tuple[Any, ...]]) -> tuple[tuple[str, ...], set[str], list[tuple[str, str, str]], list[str]]:
    """Read primary keys, single-column uniqueness, and supported foreign keys.

    Examples
    --------

        >>> _postgres_constraints([("books_pkey", "p", ["id"], True, None, [])])
        (('id',), set(), [], [])
    """
    primary = ()
    unique = set()
    references = []
    notes = []
    # PostgreSQL 18 stores not-null constraints in pg_constraint. Column rows carry nullability.
    for constraint in (row for row in constraints if row[1] != "n"):
        _, key, fields, same_schema, target, targets, *_ = constraint
        if key == "p":
            primary = tuple(fields)
        elif key == "u" and len(fields) == 1:
            unique.add(fields[0])
        elif key == "f" and same_schema and len(fields) == len(targets) == 1:
            references.append((fields[0], target, targets[0]))
        else:
            notes.append("CHECK constraint stays in the database" if key == "c"
                         else f"constraint {constraint[0]!r} stays in the database")
    return primary, unique, references, notes


async def _postgres_catalog(db: Database) -> list[CatalogTable]:
    async def read(sql: str, params: SQLBindings=()) -> list[tuple[Any, ...]]:
        return await db.execute(sql, params, fetch=True)

    result = []
    for name, kind, persistence, inherited in await read(_TABLES, (HISTORY_TABLE,)):
        if kind != "r" or persistence != "p" or inherited:
            result.append(CatalogTable(name, (), (), frozenset(), (), (), unsupported=True))
            continue

        result.append(await _catalog_table(read, name))
    return result


async def _catalog_table(read: CatalogRead, name: str) -> CatalogTable:
    """Collect the columns, constraints, and index notes for one table.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> read = AsyncMock(side_effect=[[], [("title", "text", False, "", None, "")], []])
        >>> table = run(_catalog_table(read, "books"))
        >>> table.columns[0].name
        'title'
    """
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
    notes.extend(
        f"index {index[0]!r} stays in the database"
        for index in await read(_INDEXES, (name,)) if not index[8]
    )
    return CatalogTable(name, tuple(columns), primary, frozenset(unique), tuple(references), tuple(notes))


async def inspect_catalog(database: Database) -> list[CatalogTable]:
    """Read the catalog in one read-only snapshot.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock, MagicMock
        >>> database = MagicMock(execute=AsyncMock(side_effect=[None, []]))
        >>> run(inspect_catalog(database))
        []
        >>> database.execute.await_args_list[0].args[0]
        'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'
    """
    async with database.transaction():
        await database.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return await _postgres_catalog(database)
