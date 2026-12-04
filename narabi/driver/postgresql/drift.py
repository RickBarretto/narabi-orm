"""Inspect PostgreSQL schema shapes supported by Narabi migrations."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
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
from .catalog import _COLUMNS, _CONSTRAINTS, _INDEXES, _TABLES

if TYPE_CHECKING:
    from ...core.database import Database

_TYPES = {
    "integer": "integer",
    "text": "text",
    "boolean": "boolean",
    "real": "real",
    "timestamp with time zone": "datetime",
}
_CHECK_TOKENS = re.compile(
    r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"
       |[^\W\d][\w$]*|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?
       |::|<=|>=|<>|!=|\|\||\S""",
    re.DOTALL | re.VERBOSE,
)


@dataclass(frozen=True, slots=True)
class _Constraint:
    name: str
    kind: str
    fields: tuple[str, ...]
    reference: Reference | None = None
    check: str | None = None


def normalize_check(expression: str) -> str:
    """Remove insignificant outer parentheses and formatting from a check."""
    tokens = [
        token[1:-1] if re.fullmatch(r'"[a-z_][a-z0-9_$]*"', token) else token
        for token in _CHECK_TOKENS.findall(expression)
        if not token.startswith(("--", "/*"))
    ]
    while len(tokens) > 2 and tokens[0] == "(" and tokens[-1] == ")":
        depth = 0
        for token in tokens[:-1]:
            depth += (token == "(") - (token == ")")
            if depth == 0:
                break
        else:
            tokens = tokens[1:-1]
            continue
        break
    # PostgreSQL also groups each simple comparison within AND and OR expressions.
    comparisons = {"=", "<", ">", "<=", ">=", "<>", "!="}
    combined = []
    position = 0
    while position < len(tokens):
        group = tokens[position:position + 5]
        before = tokens[position - 1].upper() if position else ""
        after = tokens[position + 5].upper() if position + 5 < len(tokens) else ""
        if (
            len(group) == 5 and group[0] == "(" and group[-1] == ")"
            and group[2] in comparisons and group[1] not in "()" and group[3] not in "()"
            and before in ("", "(", "AND", "OR") and after in ("", ")", "AND", "OR")
        ):
            combined.extend(group[1:-1])
            position += 5
        else:
            combined.append(tokens[position])
            position += 1
    return " ".join(combined)


async def constraints(database: Database, table: str) -> tuple[_Constraint, ...]:
    """Read supported constraints in the current schema, retaining their names."""
    rows = await database.execute(_CONSTRAINTS, (table,), fetch=True)
    result = []
    for row in rows:
        (
            name, kind, fields, same_schema, target, target_fields, check,
            deferrable, validated, inherited, no_inherit, on_update, on_delete, match,
        ) = row
        location = f"{table}: constraint {name!r}"
        if deferrable or not validated or inherited:
            raise ValueError(f"{location} has unsupported PostgreSQL options")
        if kind == "n":
            # PostgreSQL 18 also stores not-null constraints in pg_constraint.
            continue
        if kind == "c" and check is not None and not no_inherit:
            result.append(_Constraint(name, kind, tuple(fields), check=check))
        elif kind in ("p", "u") and len(fields) == 1:
            result.append(_Constraint(name, kind, tuple(fields)))
        elif (kind == "f" and len(fields) == len(target_fields) == 1
                and (on_update, match) == ("a", "s") and on_delete in ("a", "r")):
            if not same_schema or target is None:
                raise ValueError(f"{location} has a PostgreSQL reference outside the current schema")
            reference = Reference(target, target_fields[0], "restrict" if on_delete == "r" else None)
            result.append(_Constraint(name, kind, tuple(fields), reference))
        else:
            raise ValueError(f"{location} has an unsupported PostgreSQL definition")
    return tuple(result)


async def _indexes(database: Database, table: str) -> tuple[Index, ...]:
    indexes = []
    for row in await database.execute(_INDEXES, (table,), fetch=True):
        name, unique, method, valid, partial, expression, included, nulls_equal, constraint, fields, custom = row
        if (
            method != "btree" or not valid or partial or expression or included
            or nulls_equal or custom or not fields or None in fields
        ):
            raise ValueError(f"{table}: unsupported PostgreSQL index {name!r}")
        if not constraint:
            indexes.append(Index(tuple(fields), name=name, unique=unique))
    return tuple(indexes)


async def _table(database: Database, name: str) -> Table:
    primary, uniques, references, checks = set(), set(), {}, []
    for constraint in await constraints(database, name):
        if constraint.kind == "p":
            primary.update(constraint.fields)
        elif constraint.kind == "u":
            uniques.update(constraint.fields)
        elif constraint.kind == "c":
            checks.append(constraint.check)
        else:
            column, = constraint.fields
            if column in references:
                raise ValueError(f"{name}.{column}: multiple PostgreSQL references")
            references[column] = constraint.reference

    columns = []
    for column, declared, not_null, identity, default, generated, ordinary_collation, default_sequence in (
        await database.execute(_COLUMNS, (name,), fetch=True)
    ):
        kind = _TYPES.get(declared)
        if (
            kind is None or generated or not ordinary_collation
            or identity not in ("", "d") or (identity and not default_sequence)
        ):
            raise ValueError(f"{name}.{column}: unsupported PostgreSQL column definition")
        columns.append(Column(
            column, kind, primary=column in primary, nullable=not not_null,
            unique=column in uniques, auto_increment=bool(identity), references=references.get(column),
            default=None if default is None or identity else _integer_default(default, kind, f"{name}.{column}"),
        ))
    return Table(name, tuple(columns), await _indexes(database, name), tuple(checks))


def _canonical_checks(schema: Schema) -> Schema:
    return replace(schema, tables=tuple(
        replace(table, checks=tuple(normalize_check(check) for check in table.checks))
        for table in schema.tables
    ))


async def postgresql_drift(database: Database, expected: Schema) -> tuple[Change, ...]:
    """Report structural differences from history in the current PostgreSQL schema."""
    if database.backend != "postgresql":
        raise ValueError("PostgreSQL schema drift inspection requires PostgreSQL")
    expected.validate()
    tables = []
    async with database._operation():
        rows = await database.execute(_TABLES, (HISTORY_TABLE,), fetch=True)
        for name, kind, persistence, inherited in rows:
            if kind != "r" or persistence != "p" or inherited:
                raise ValueError(f"{name}: unsupported PostgreSQL table definition")
            tables.append(await _table(database, name))
        changes = diff(_canonical_checks(expected), _canonical_checks(Schema(tuple(tables))), allow_drop_add=True)
        return changes or await lookup_drift(database, expected)
