"""Record structural changes without opening a database connection."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
import re

from ..fields import Indexed, Primary, Unique, describe
from .schema import Column, Index, Reference, Schema, Table


_KINDS = {int: "integer", str: "text", bool: "boolean", float: "real", datetime: "datetime"}
_COLUMN_MARKERS = {(Primary,), (Unique,), (Indexed,)}
_SQL_NAMES = re.compile(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|\[(?:\]\]|[^\]])*\]|`(?:``|[^`])*`|[^\W\d][\w$]*""")


class TableBuilder:
    """Collect a single table's historical columns, indexes, and checks."""

    def __init__(self, name: str):
        self._name = name
        self._columns: list[Column] = []
        self._indexes: list[Index] = []
        self._checks: list[str] = []

    def add(
        self,
        name: str,
        annotation: object,
        *,
        references: tuple[str, str] | None = None,
        auto_increment: bool = False,
    ) -> None:
        if any(column.name == name for column in self._columns):
            raise ValueError(f"{self._name}: column {name!r} already exists")
        field = self._describe(name, annotation)
        reference = None
        if references is not None:
            if not isinstance(references, tuple) or len(references) != 2:
                raise TypeError("references must be a (table, field) pair")
            reference = Reference(*references)
        self._columns.append(Column(
            name,
            _KINDS[field.type],
            primary=(Primary,) in field.markers,
            nullable=field.nullable,
            unique=(Unique,) in field.markers,
            auto_increment=auto_increment,
            references=reference,
        ))
        if (Indexed,) in field.markers:
            self.index(name)

    def _describe(self, name, annotation):
        field = describe(annotation)
        if field.type not in _KINDS or any(marker not in _COLUMN_MARKERS for marker in field.markers):
            raise TypeError(f"Unsupported migration column annotation for {self._name}.{name}")
        return field

    def timestamps(self) -> None:
        self.add("created_at", datetime)
        self.add("updated_at", datetime)

    def _default_index_name(self, number):
        return f"{self._name}_idx_{number}"

    def index(self, *fields: str, name: str | None = None, unique: bool = False) -> None:
        if name is None:
            existing = {
                index.name or self._default_index_name(number)
                for number, index in enumerate(self._indexes, 1)
            }
            number = len(self._indexes) + 1
            if self._default_index_name(number) in existing:
                while self._default_index_name(number) in existing:
                    number += 1
                name = self._default_index_name(number)
        self._indexes.append(Index(fields, name=name, unique=unique))

    def check(self, expression: str) -> None:
        self._checks.append(expression)

    def _build(self) -> Table:
        return Table(self._name, tuple(self._columns), tuple(self._indexes), tuple(self._checks))


class TableEditor(TableBuilder):
    """Record changes to a table already present in the replayed schema."""

    def __init__(self, table: Table):
        super().__init__(table.name)
        self._columns = list(table.columns)
        self._indexes = list(table.indexes)
        self._checks = list(table.checks)
        self._renames: list[tuple[str, str]] = []

    def _position(self, name: str) -> int:
        for position, column in enumerate(self._columns):
            if column.name == name:
                return position
        raise ValueError(f"{self._name}: unknown column {name!r}")

    def _check_dependencies(self, name: str) -> None:
        for check in self._checks:
            names = set()
            for token in _SQL_NAMES.findall(check):
                if token.startswith("'"):
                    continue
                if token[0] in '"`[':
                    quote = token[-1]
                    token = token[1:-1].replace(quote * 2, quote)
                names.add(token.casefold())
            if name.casefold() in names:
                raise ValueError(
                    f"{self._name}.{name}: remove the dependent CHECK with drop_check() first"
                )

    def rename(self, name: str, *, to: str) -> None:
        position = self._position(name)
        if any(column.name == to for column in self._columns):
            raise ValueError(f"{self._name}: column {to!r} already exists")
        self._check_dependencies(name)
        self._columns[position] = replace(self._columns[position], name=to)
        self._columns = [self._rename_reference(column, name, to) for column in self._columns]
        self._indexes = [
            replace(index, fields=tuple(to if field == name else field for field in index.fields))
            for index in self._indexes
        ]
        self._renames.append((name, to))

    def _rename_reference(self, column: Column, old: str, new: str) -> Column:
        if column.references == Reference(self._name, old):
            return replace(column, references=Reference(self._name, new))
        return column

    def change(self, name: str, annotation: object) -> None:
        position = self._position(name)
        current = self._columns[position]
        field = self._describe(name, annotation)
        self._columns[position] = replace(
            current, kind=_KINDS[field.type], nullable=field.nullable,
            primary=current.primary or (Primary,) in field.markers,
            unique=current.unique or (Unique,) in field.markers,
        )
        if (Indexed,) in field.markers and not any(index.fields == (name,) for index in self._indexes):
            self.index(name)

    def require(self, name: str) -> None:
        position = self._position(name)
        self._columns[position] = replace(self._columns[position], nullable=False)

    def optional(self, name: str) -> None:
        position = self._position(name)
        self._columns[position] = replace(self._columns[position], nullable=True)

    def unique(self, *fields: str) -> None:
        if len(fields) == 1:
            position = self._position(fields[0])
            self._columns[position] = replace(self._columns[position], unique=True)
        else:
            self.index(*fields, unique=True)

    def remove(self, name: str) -> None:
        position = self._position(name)
        self._check_dependencies(name)
        del self._columns[position]
        retained = []
        for number, index in enumerate(self._indexes, 1):
            if name in index.fields:
                continue
            if index.name is None and number != len(retained) + 1:
                index = replace(index, name=self._default_index_name(number))
            retained.append(index)
        self._indexes = retained

    def drop_check(self, expression: str) -> None:
        try:
            self._checks.remove(expression)
        except ValueError as error:
            raise ValueError(f"{self._name}: unknown CHECK {expression!r}") from error

    def _apply(self, schema: Schema) -> Schema:
        updated = []
        for table in schema.tables:
            if table.name == self._name:
                updated.append(self._build())
                continue
            columns = table.columns
            for old, new in self._renames:
                columns = tuple(self._rename_reference(column, old, new) for column in columns)
            updated.append(table if columns == table.columns else replace(table, columns=columns))
        return replace(schema, tables=tuple(updated))


class StructuralQuery:
    """The schema-only operations available to a structural migration step."""

    def __init__(self, schema: Schema):
        self._schema = schema

    @property
    def schema(self) -> Schema:
        return self._schema

    @asynccontextmanager
    async def create(self, name: str) -> AsyncIterator[TableBuilder]:
        builder = TableBuilder(name)
        yield builder
        self._schema = self._schema.add_table(builder._build())


    @asynccontextmanager
    async def table(self, name: str) -> AsyncIterator[TableEditor]:
        try:
            original = self._schema.table(name)
        except KeyError as error:
            raise ValueError(f"Unknown table {name!r}") from error
        editor = TableEditor(original)
        yield editor
        if self._schema.table(name) != original:
            raise ValueError(f"{name}: table changed while its editor was open")
        self._schema = editor._apply(self._schema)
