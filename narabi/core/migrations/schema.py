"""Immutable schema declarations produced by migration replay."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import cast

from ..schema.definitions import _TYPES, generate_sql

HISTORY_TABLE = "_narabi_migrations"
COLUMN_KINDS: dict[object, str] = {annotation: kind for kind, annotation in _TYPES.items()}


def _integer_default(expression: str, kind: str | None, location: str) -> int:
    """Read integer literals only, including the forms emitted by the catalogs."""
    expression = expression.strip()
    while expression.startswith("(") and expression.endswith(")"):
        expression = expression[1:-1].strip()
    match = re.fullmatch(r"([+-]?[0-9]+)|'([+-]?[0-9]+)'::integer", expression)
    if kind != "integer" or match is None:
        raise ValueError(f"{location}: unsupported column default")
    return int(match[1] or match[2])


def _validate_name(name: str) -> None:
    if not isinstance(name, str) or not name or "\0" in name:
        raise ValueError("Expected a nonempty name without null characters")


@dataclass(frozen=True, slots=True)
class Reference:
    table: str
    field: str
    on_delete: str | None = None

    def __post_init__(self) -> None:
        _validate_name(self.table)
        _validate_name(self.field)
        if self.on_delete not in (None, "restrict"):
            raise ValueError("Unsupported foreign-key deletion action")


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    kind: str
    primary: bool = False
    nullable: bool = False
    unique: bool = False
    auto_increment: bool = False
    references: Reference | None = None
    default: int | None = None

    def __post_init__(self) -> None:
        _validate_name(self.name)
        if self.kind not in _TYPES:
            raise ValueError(f"{self.name}: unsupported column type {self.kind!r}")
        flags = ("primary", "nullable", "unique", "auto_increment")
        invalid = next((name for name in flags if type(getattr(self, name)) is not bool), None)
        if invalid is not None:
            raise ValueError(f"{self.name}: {invalid} must be a boolean")
        if self.primary and self.nullable:
            raise ValueError(f"{self.name}: primary columns cannot be nullable")
        if self.auto_increment and (self.kind != "integer" or not self.primary):
            raise ValueError(f"{self.name}: generated IDs require an integer primary column")
        self._validate_default()

    def _validate_default(self) -> None:
        """Validate defaults supported by schema migrations.

        Examples
        --------

            >>> Column("quantity", "integer", default=3).default
            3
        """
        if self.default is not None and (
            self.kind != "integer" or type(self.default) is not int or self.auto_increment
            or not -(2**31) <= self.default < 2**31
        ):
            raise ValueError(f"{self.name}: expected a 32-bit integer default on a non-generated integer column")

    def _definition(self) -> dict:
        result = {
            "name": self.name,
            "type": self.kind,
            "primary": self.primary,
            "nullable": self.nullable,
            "unique": self.unique,
            "auto_increment": self.auto_increment,
        }
        if self.default is not None:
            result["default"] = self.default
        if self.references is not None:
            result["references"] = {"table": self.references.table, "field": self.references.field}
            if self.references.on_delete is not None:
                result["references"]["on_delete"] = self.references.on_delete
        return result


@dataclass(frozen=True, slots=True)
class Index:
    fields: tuple[str, ...]
    name: str | None = None
    unique: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "fields", tuple(self.fields))
        for name in self.fields:
            _validate_name(name)
        if not self.fields or len(set(self.fields)) != len(self.fields):
            raise ValueError("Index fields must be nonempty and unique")
        if self.name is not None:
            _validate_name(self.name)
        if type(self.unique) is not bool:
            raise ValueError("Index unique flag must be a boolean")

    def _definition(self) -> dict:
        result = {"fields": self.fields, "unique": self.unique}
        if self.name is not None:
            result["name"] = self.name
        return result


@dataclass(frozen=True, slots=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    indexes: tuple[Index, ...] = ()
    checks: tuple[str, ...] = ()
    lookup: tuple[tuple[int, str, int | str], ...] | None = None
    retired: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        _validate_name(self.name)
        object.__setattr__(self, "columns", tuple(self.columns))
        object.__setattr__(self, "indexes", tuple(self.indexes))
        object.__setattr__(self, "checks", tuple(self.checks))
        if self.lookup is not None:
            from .lookup import lookup_rows

            rows = lookup_rows({key: (name, value) for key, name, value in self.lookup})
            kinds = {c.name: c.kind for c in self.columns}
            if (len(rows) != len(self.lookup) or set(kinds) != {"id", "name", "value"}
                    or kinds["id"] != "integer" or kinds["name"] != "text"
                    or kinds["value"] not in ("integer", "text")
                    or any(type(value) is not _TYPES[kinds["value"]] for _, _, value in rows)
                    or any(key in self.retired for key, _, _ in rows)):
                raise ValueError(f"{self.name}: invalid enum lookup definition")
            object.__setattr__(self, "lookup", rows)
        self._validate_members()

    def _validate_members(self) -> None:
        """Check that a table's columns, indexes, and constraints agree.

        Examples
        --------

            >>> Table("items", ())
            Traceback (most recent call last):
            ...
            ValueError: items: columns must be nonempty and unique
        """
        names = {column.name for column in self.columns}
        if not names or len(names) != len(self.columns):
            raise ValueError(f"{self.name}: columns must be nonempty and unique")
        if sum(column.primary for column in self.columns) > 1:
            raise ValueError(f"{self.name}: only one primary column is supported")
        if any(not names.issuperset(index.fields) for index in self.indexes):
            raise ValueError(f"{self.name}: index must name existing columns")
        if any(not isinstance(check, str) or not check.strip() or "\0" in check for check in self.checks):
            raise ValueError(f"{self.name}: check must be a nonempty SQL expression")

    def _definition(self) -> dict:
        result = {
            "name": self.name,
            "fields": [field._definition() for field in self.columns],
            "indexes": [index._definition() for index in self.indexes],
            "checks": self.checks,
        }
        if self.lookup is not None:
            result["lookup"] = self.lookup
            result["retired"] = self.retired
        return result


def _validate_reference(columns: Mapping[tuple[str, str], Column], table: Table, column: Column) -> None:
    """Check that a foreign key points to a compatible unique column.

    Examples
    --------

        >>> target = Column("id", "integer", primary=True)
        >>> member = Column("team_id", "integer", references=Reference("team", "id"))
        >>> _validate_reference({("team", "id"): target}, Table("member", (member,)), member) is None
        True
    """
    reference = cast(Reference, column.references)
    target = columns.get((reference.table, reference.field))
    location = f"{table.name}.{column.name}"
    if target is None:
        raise ValueError(f"{location}: unknown reference {reference.table}.{reference.field}")
    if target.kind != column.kind:
        raise ValueError(f"{location}: referenced column must have the same type")
    if not (target.primary or target.unique):
        raise ValueError(f"{location}: referenced column must be primary or unique")


@dataclass(frozen=True, slots=True)
class Schema:
    tables: tuple[Table, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "tables", tuple(self.tables))
        names = set()
        for table in self.tables:
            if table.name in names:
                raise ValueError(f"Schema contains duplicate table {table.name!r}")
            names.add(table.name)

    def table(self, name: str) -> Table:
        for table in self.tables:
            if table.name == name:
                return table
        raise KeyError(name)

    def add_table(self, table: Table) -> "Schema":
        return replace(self, tables=(*self.tables, table))

    def validate(self) -> None:
        """Validate references after all tables have been declared."""
        columns = {
            (table.name, column.name): column
            for table in self.tables
            for column in table.columns
        }
        indexes = set()
        for table in self.tables:
            for number, index in enumerate(table.indexes, 1):
                index_name = index.name or f"{table.name}_idx_{number}"
                if index_name in indexes:
                    raise ValueError(f"Duplicate index: {index_name}")
                indexes.add(index_name)
            for column in (column for column in table.columns if column.references is not None):
                _validate_reference(columns, table, column)

    def to_sql(self, dialect: str) -> str:
        self.validate()
        return generate_sql({"tables": [table._definition() for table in self.tables]}, dialect)
