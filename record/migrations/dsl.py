"""Record table creation without opening a database connection."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from ..fields import Indexed, Primary, Unique, describe
from .schema import Column, Index, Reference, Schema, Table


_KINDS = {int: "integer", str: "text", bool: "boolean", float: "real", datetime: "datetime"}
_COLUMN_MARKERS = {(Primary,), (Unique,), (Indexed,)}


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
        field = describe(annotation)
        if field.type not in _KINDS or any(marker not in _COLUMN_MARKERS for marker in field.markers):
            raise TypeError(f"Unsupported migration column annotation for {self._name}.{name}")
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

    def timestamps(self) -> None:
        self.add("created_at", datetime)
        self.add("updated_at", datetime)

    def index(self, *fields: str, name: str | None = None, unique: bool = False) -> None:
        self._indexes.append(Index(fields, name=name, unique=unique))

    def check(self, expression: str) -> None:
        self._checks.append(expression)

    def _build(self) -> Table:
        return Table(self._name, tuple(self._columns), tuple(self._indexes), tuple(self._checks))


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
