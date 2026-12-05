"""Record structural changes without opening a database connection."""

import re
from collections.abc import AsyncGenerator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime

import attrs

from ..fields import Field, Indexed, Primary, Unique, describe
from .schema import COLUMN_KINDS, Column, Index, Reference, Schema, Table

_UNCHANGED = object()


def _reference(value: object) -> Reference | None:
    if value is None:
        return None
    if not isinstance(value, tuple) or len(value) not in (2, 3):
        raise TypeError("references must be (table, field) or (table, field, on_delete)")
    return Reference(*value)


_COLUMN_MARKERS = {(Primary,), (Unique,), (Indexed,)}
_SQL_NAMES = re.compile(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|\[(?:\]\]|[^\]])*\]|`(?:``|[^`])*`|[^\W\d][\w$]*""")


@attrs.define(eq=False, repr=False, slots=False, match_args=False)
class TableBuilder:
    """Collect a single table's historical columns, indexes, and checks."""

    _name: str = attrs.field(alias="name")
    _columns: list[Column] = attrs.field(factory=list, init=False)
    _indexes: list[Index] = attrs.field(factory=list, init=False)
    _checks: list[str] = attrs.field(factory=list, init=False)
    _lookup: tuple[tuple[int, str, int | str], ...] | None = attrs.field(default=None, init=False)
    _retired: tuple[int, ...] = attrs.field(default=(), init=False)

    def add(
        self,
        name: str,
        annotation: object,
        *,
        references: tuple[str, str] | tuple[str, str, str] | None = None,
        auto_increment: bool = False,
        default: int | None = None,
    ) -> None:
        if any(column.name == name for column in self._columns):
            raise ValueError(f"{self._name}: column {name!r} already exists")
        field = self._describe(name, annotation)
        self._columns.append(Column(
            name,
            COLUMN_KINDS[field.type],
            primary=(Primary,) in field.markers,
            nullable=field.nullable,
            unique=(Unique,) in field.markers,
            auto_increment=auto_increment,
            references=_reference(references), default=default,
        ))
        if (Indexed,) in field.markers:
            self.index(name)

    def _describe(self, name: str, annotation: object) -> Field:
        field = describe(annotation)
        if field.type not in COLUMN_KINDS or any(marker not in _COLUMN_MARKERS for marker in field.markers):
            raise TypeError(f"Unsupported migration column annotation for {self._name}.{name}")
        return field

    def timestamps(self) -> None:
        self.add("created_at", datetime)
        self.add("updated_at", datetime)

    def _default_index_name(self, number: int) -> str:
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

    def enum_values(self, mapping: Mapping[int, tuple[str, int | str]], *, retired: Iterable[int] | None = None) -> None:
        """Set the active lookup rows while retaining their storage IDs."""
        from .lookup import lookup_rows

        rows = lookup_rows(mapping)
        active = {key for key, _, _ in rows}
        if retired is not None:
            if not getattr(self, "_restoring_enums", False):
                raise ValueError("Only an explicit rollback may restore retired enum IDs")
            self._retired = tuple(sorted(set(retired)))
        else:
            if active.intersection(self._retired):
                raise ValueError(f"{self._name}: enum lookup IDs cannot be reused")
            removed = {key for key, _, _ in self._lookup or ()} - active
            self._retired = tuple(sorted(set(self._retired) | removed))
        self._lookup = rows

    def _build(self) -> Table:
        return Table(self._name, tuple(self._columns), tuple(self._indexes), tuple(self._checks), self._lookup, self._retired)


class TableEditor(TableBuilder):
    _restoring_enums: bool

    """Record changes to a table already present in the replayed schema."""

    def __init__(self, table: Table) -> None:
        super().__init__(table.name)
        self._columns = list(table.columns)
        self._indexes = list(table.indexes)
        self._checks = list(table.checks)
        self._lookup = table.lookup
        self._retired = table.retired
        self._renames: list[tuple[str, str]] = []
        self._origins = {column.name: column.name for column in table.columns}
        self._stored_renames: list[tuple[str, str]] = []

    def _position(self, name: str) -> int:
        for position, column in enumerate(self._columns):
            if column.name == name:
                return position
        raise ValueError(f"{self._name}: unknown column {name!r}")

    def _check_dependencies(self, name: str) -> None:
        for check in self._checks:
            names = {
                (token[1:-1].replace(token[-1] * 2, token[-1]) if token[0] in '"`[' else token).casefold()
                for token in _SQL_NAMES.findall(check)
                if not token.startswith("'")
            }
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
        if name in self._origins:
            self._origins[to] = self._origins.pop(name)
            self._stored_renames.append((name, to))

    def _rename_reference(self, column: Column, old: str, new: str) -> Column:
        reference = column.references
        if reference is not None and (reference.table, reference.field) == (self._name, old):
            return replace(column, references=replace(reference, field=new))
        return column

    # Each keyword independently overrides one existing property of the column.
    def change(  # noqa: PLR0913
        self, name: str, annotation: object, *,
        primary: bool | None = None, unique: bool | None = None,
        auto_increment: bool | None = None, references: object = _UNCHANGED,
        default: object = _UNCHANGED,
    ) -> None:
        position = self._position(name)
        current = self._columns[position]
        field = self._describe(name, annotation)
        self._columns[position] = replace(
            current, kind=COLUMN_KINDS[field.type], nullable=field.nullable,
            primary=(current.primary or (Primary,) in field.markers) if primary is None else primary,
            unique=(current.unique or (Unique,) in field.markers) if unique is None else unique,
            auto_increment=current.auto_increment if auto_increment is None else auto_increment,
            references=current.references if references is _UNCHANGED else _reference(references),
            default=current.default if default is _UNCHANGED else default,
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
        self._origins.pop(name, None)
        self._remove_indexes({number for number, index in enumerate(self._indexes, 1) if name in index.fields})

    def drop_index(self, name: str) -> None:
        for number, index in enumerate(self._indexes, 1):
            if (index.name or self._default_index_name(number)) == name:
                self._remove_indexes({number})
                return
        raise ValueError(f"{self._name}: unknown index {name!r}")

    def _remove_indexes(self, removed: set[int]) -> None:
        retained = []
        for number, index in enumerate(self._indexes, 1):
            if number in removed:
                continue
            if index.name is None and number != len(retained) + 1:
                index = replace(index, name=self._default_index_name(number))
            retained.append(index)
        self._indexes = retained

    def drop_check(self, expression: str) -> None:
        checks = [check for check in self._checks if check.strip() != expression.strip()]
        if len(checks) == len(self._checks):
            raise ValueError(f"{self._name}: unknown CHECK {expression!r}")
        self._checks = checks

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


@attrs.define(eq=False, repr=False, slots=False, match_args=False)
class StructuralQuery:
    """The schema-only operations available to a structural migration step."""

    _schema: Schema = attrs.field(alias="schema")

    @property
    def schema(self) -> Schema:
        return self._schema

    @asynccontextmanager
    async def create(self, name: str) -> AsyncGenerator[TableBuilder]:
        builder = TableBuilder(name)
        yield builder
        self._schema = self._schema.add_table(builder._build())

    def drop(self, name: str) -> None:
        tables = tuple(table for table in self._schema.tables if table.name != name)
        if len(tables) == len(self._schema.tables):
            raise ValueError(f"Unknown table {name!r}")
        self._schema = replace(self._schema, tables=tables)

    @asynccontextmanager
    async def table(self, name: str) -> AsyncGenerator[TableEditor]:
        try:
            original = self._schema.table(name)
        except KeyError as error:
            raise ValueError(f"Unknown table {name!r}") from error
        editor = TableEditor(original)
        editor._restoring_enums = getattr(self, "_restoring_enums", False)
        yield editor
        if self._schema.table(name) != original:
            raise ValueError(f"{name}: table changed while its editor was open")
        self._schema = editor._apply(self._schema)
