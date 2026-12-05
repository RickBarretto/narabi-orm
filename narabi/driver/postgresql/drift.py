"""Inspect PostgreSQL schema shapes supported by Narabi migrations.

Read the PostgreSQL catalog in the selected schema and translate supported
objects into migration definitions. Keep catalog interpretation here so
the shared diff compares the same schema representation for both drivers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast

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
    tokens = _strip_outer_parentheses(tokens)
    # PostgreSQL also groups each simple comparison within AND and OR expressions.
    comparisons = {"=", "<", ">", "<=", ">=", "<>", "!="}
    combined = []
    position = 0
    comparison_size = len(('(', 'left', 'operator', 'right', ')'))
    while position < len(tokens):
        group = tokens[position:position + comparison_size]
        before = tokens[position - 1].upper() if position else ""
        following = position + comparison_size
        after = tokens[following].upper() if following < len(tokens) else ""
        if (
            len(group) == comparison_size and group[0] == "(" and group[-1] == ")"
            and group[2] in comparisons and group[1] not in "()" and group[3] not in "()"
            and before in ("", "(", "AND", "OR") and after in ("", ")", "AND", "OR")
        ):
            combined.extend(group[1:-1])
            position = following
        else:
            combined.append(tokens[position])
            position += 1
    return " ".join(combined)


def _strip_outer_parentheses(tokens: list[str]) -> list[str]:
    """Remove enclosing pairs while preserving neighboring expression groups.

    Examples
    --------

        >>> _strip_outer_parentheses(["(", "(", "x", ")", ")"])
        ['x']
    """
    pair_size = len("()")
    while len(tokens) > pair_size and tokens[0] == "(" and tokens[-1] == ")":
        depth = 0
        for token in tokens[:-1]:
            # Ruff S105 flags these SQL punctuation tokens.
            depth += (token == "(") - (token == ")")
            if depth == 0:
                break
        else:
            tokens = tokens[1:-1]
            continue
        break
    return tokens


async def constraints(database: Database, table: str) -> tuple[_Constraint, ...]:
    """Read supported constraints in the current schema, retaining their names."""
    rows = await database.execute(_CONSTRAINTS, (table,), fetch=True)
    return tuple(constraint for row in rows if (constraint := _read_constraint(table, row)) is not None)


def _read_constraint(table: str, row: tuple[Any, ...]) -> _Constraint | None:
    """Read a single catalog constraint and validate its PostgreSQL options.

    Examples
    --------

        >>> row = ("books_pkey", "p", ["id"], True, None, [], None, False, True, False, False, "a", "a", "s")
        >>> _read_constraint("books", row).fields
        ('id',)
    """
    (
        name, kind, fields, same_schema, target, target_fields, check,
        deferrable, validated, inherited, no_inherit, on_update, on_delete, match,
    ) = row
    location = f"{table}: constraint {name!r}"
    if deferrable or not validated or inherited:
        raise ValueError(f"{location} has unsupported PostgreSQL options")
    if kind == "n":
        # PostgreSQL 18 also stores not-null constraints in pg_constraint.
        return None
    if kind == "f":
        return _read_foreign_key(row, location)
    return _read_simple_constraint(row, location)


def _read_simple_constraint(row: tuple[Any, ...], location: str) -> _Constraint:
    """Read a PostgreSQL check, primary-key, or unique constraint.

    Examples
    --------

        >>> _read_simple_constraint(("books_pkey", "p", ["id"], True, None, [], None, False, True, False, False, "a", "a", "s"), "books")
        _Constraint(name='books_pkey', kind='p', fields=('id',), reference=None, check=None)
    """
    name, kind, fields, _, _, _, check, _, _, _, no_inherit, _, _, _ = row
    if kind == "c" and check is not None and not no_inherit:
        return _Constraint(name, kind, tuple(fields), check=check)
    if kind in ("p", "u") and len(fields) == 1:
        return _Constraint(name, kind, tuple(fields))
    raise ValueError(f"{location} has an unsupported PostgreSQL definition")


def _read_foreign_key(row: tuple[Any, ...], location: str) -> _Constraint:
    """Read a supported single-column PostgreSQL foreign key.

    Examples
    --------

        >>> _read_foreign_key(("books_author_id_fkey", "f", ["author_id"], True, "authors", ["id"], None, False, True, False, False, "a", "r", "s"), "books")
        _Constraint(name='books_author_id_fkey', kind='f', fields=('author_id',), reference=Reference(table='authors', field='id', on_delete='restrict'), check=None)
    """
    name, _, fields, same_schema, target, target_fields, _, _, _, _, _, on_update, on_delete, match = row
    if (len(fields) != len(target_fields) or len(fields) != 1
            or (on_update, match) != ("a", "s") or on_delete not in ("a", "r")):
        raise ValueError(f"{location}: constraint {name!r} has an unsupported PostgreSQL definition")
    reference = _constraint_reference(location, same_schema, target, target_fields[0], on_delete)
    return _Constraint(name, "f", tuple(fields), reference)


def _constraint_reference(location: str, same_schema: bool, target: str | None, field: str, on_delete: str) -> Reference:
    """Read an in-schema PostgreSQL reference and its delete behavior.

    Examples
    --------

        >>> _constraint_reference("books", True, "authors", "id", "r").on_delete
        'restrict'
    """
    if not same_schema or target is None:
        raise ValueError(f"{location} has a PostgreSQL reference outside the current schema")
    return Reference(target, field, "restrict" if on_delete == "r" else None)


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


def _group_constraints(name: str, constraints: tuple[_Constraint, ...]) -> tuple[set[str], set[str], dict[str, Reference], list[str]]:
    """Collect the primary, unique, foreign-key, and check constraints for a table.

    Examples
    --------

        >>> _group_constraints("books", (_Constraint("pkey", "p", ("id",)),))
        ({'id'}, set(), {}, [])
    """
    primary, uniques, references, checks = set(), set(), {}, []
    for constraint in constraints:
        if constraint.kind == "p":
            primary.update(constraint.fields)
        elif constraint.kind == "u":
            uniques.update(constraint.fields)
        elif constraint.kind == "c":
            checks.append(constraint.check)
        else:
            _register_reference(references, name, constraint)
    return primary, uniques, references, checks


def _register_reference(references: dict[str, Reference], table: str, constraint: _Constraint) -> None:
    """Assign a catalog reference to its source column.

    Examples
    --------

        >>> references = {}
        >>> constraint = _Constraint("fk", "f", ("author_id",), Reference("authors", "id"))
        >>> _register_reference(references, "books", constraint)
        >>> references["author_id"].table
        'authors'
    """
    column, = constraint.fields
    if column in references:
        raise ValueError(f"{table}.{column}: multiple PostgreSQL references")
    references[column] = cast(Reference, constraint.reference)


async def _table(database: Database, name: str) -> Table:
    primary, uniques, references, checks = _group_constraints(name, await constraints(database, name))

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
