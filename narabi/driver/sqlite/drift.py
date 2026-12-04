"""Inspect the SQLite schema shapes supported by Narabi migrations.

Compare supported SQLite catalog structures with the expected migration
schema. Catalog reads preserve column and constraint metadata for the
comparison. Unsupported definitions raise errors so a schema mismatch
cannot be mistaken for a clean database.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ...core.migrations.diff import Change, diff
from ...core.migrations.lookup import lookup_drift
from ...core.migrations.schema import (
    HISTORY_TABLE,
    Column,
    Index,
    Reference,
    Schema,
    Table,
    _integer_default,
)

if TYPE_CHECKING:
    from ...core.database import Database


_TYPES = {"INTEGER": "integer", "TEXT": "text", "BOOLEAN": "boolean", "REAL": "real"}
_TOKENS = re.compile(
    r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"|\[[^\]]*\]|`(?:``|[^`])*`|[A-Za-z_][\w$]*|[()]""",
    re.DOTALL,
)


def _sql_tokens(sql: str) -> list[re.Match[str]]:
    return [match for match in _TOKENS.finditer(sql) if not match[0].startswith(("--", "/*"))]


def _checks(sql: str, tokens: list[re.Match[str]]) -> tuple[str, ...]:
    checks = []
    for position, token in enumerate(tokens[:-1]):
        if token[0].upper() != "CHECK" or tokens[position + 1][0] != "(":
            continue
        start = tokens[position + 1].end()
        if (end := _closing_parenthesis(tokens[position + 2:])) is not None:
            checks.append(sql[start:end].strip())
    return tuple(checks)


def _closing_parenthesis(tokens: list[re.Match[str]]) -> int | None:
    """Find the closing offset after an already consumed opening parenthesis.

    Examples
    --------

        >>> _closing_parenthesis(_sql_tokens("(n) )"))
        4
    """
    depth = 1
    for token in tokens:
        depth += (token[0] == "(") - (token[0] == ")")
        if not depth:
            return token.start()
    return None


async def _foreign_keys(database: Database, table: str) -> dict[str, Reference]:
    rows = await database.execute(
        'SELECT id, seq, "table", "from", "to", on_update, on_delete, match '
        'FROM pragma_foreign_key_list(?)', (table,), fetch=True,
    )
    references = {}
    for _, sequence, target, source, column, on_update, on_delete, match in rows:
        if (sequence or source in references or column is None or (on_update, match) != ("NO ACTION", "NONE")
                or on_delete not in ("NO ACTION", "RESTRICT")):
            raise ValueError(f"{table}: unsupported SQLite foreign key")
        references[source] = Reference(target, column, "restrict" if on_delete == "RESTRICT" else None)
    return references


async def _indexes(database: Database, table: str) -> tuple[set[str], tuple[Index, ...]]:
    rows = await database.execute(
        'SELECT name, "unique", origin, partial FROM pragma_index_list(?) ORDER BY name',
        (table,), fetch=True,
    )
    uniques = set()
    indexes = []
    for name, unique, origin, partial in (row for row in rows if row[2] != "pk"):
        index_fields = await database.execute(
            'SELECT name, "desc", coll FROM pragma_index_xinfo(?) WHERE "key" ORDER BY seqno',
            (name,), fetch=True,
        )
        if partial or any(
            field is None or descending or collation.upper() != "BINARY"
            for field, descending, collation in index_fields
        ):
            raise ValueError(f"{table}: unsupported SQLite index {name!r}")
        fields = tuple(field for field, _, _ in index_fields)
        if origin != "u":
            indexes.append(Index(fields, name=name, unique=bool(unique)))
            continue
        field, *remaining = fields or (None,)
        if field is None or remaining:
            raise ValueError(f"{table}: unsupported SQLite unique constraint {name!r}")
        uniques.add(field)
    return uniques, tuple(indexes)


async def _table(database: Database, name: str, sql: str, datetime_columns: set[tuple[str, str]]) -> Table:
    tokens = _sql_tokens(sql)
    words = {token[0].upper() for token in tokens}
    references = await _foreign_keys(database, name)
    uniques, indexes = await _indexes(database, name)
    rows = await database.execute(
        'SELECT name, type, "notnull", dflt_value, pk, hidden '
        'FROM pragma_table_xinfo(?) ORDER BY cid', (name,), fetch=True,
    )
    columns = []
    for column, declared, not_null, default, primary, hidden in rows:
        kind = _TYPES.get(declared.upper())
        if kind is None or hidden or primary > 1:
            raise ValueError(f"{name}.{column}: unsupported SQLite column definition")
        if primary and not not_null and kind != "integer":
            raise ValueError(f"{name}.{column}: unsupported nullable SQLite primary key")
        if kind == "text" and (name, column) in datetime_columns:
            kind = "datetime"
        columns.append(Column(
            column, kind, primary=bool(primary), nullable=not (primary or not_null),
            unique=column in uniques, auto_increment=bool(primary and "AUTOINCREMENT" in words),
            references=references.get(column),
            default=None if default is None else _integer_default(default, kind, f"{name}.{column}"),
        ))
    return Table(name, tuple(columns), indexes, _checks(sql, tokens))


async def sqlite_drift(database: "Database", expected: Schema) -> tuple[Change, ...]:
    """Report structural differences from expected history to a live SQLite database."""
    if database.backend != "sqlite":
        raise ValueError("Live schema drift inspection currently supports SQLite")
    expected.validate()
    datetime_columns = {
        (table.name, column.name)
        for table in expected.tables for column in table.columns
        if column.kind == "datetime"
    }
    tables = []
    async with database._operation():
        rows = await database.execute(
            "SELECT name, sql FROM sqlite_schema WHERE type = 'table' "
            "AND name NOT GLOB 'sqlite_*' AND lower(name) <> ? ORDER BY name",
            (HISTORY_TABLE,), fetch=True,
        )
        for name, sql in rows:
            tables.append(await _table(database, name, sql, datetime_columns))
        changes = diff(expected, Schema(tuple(tables)), allow_drop_add=True)
        return changes or await lookup_drift(database, expected)
