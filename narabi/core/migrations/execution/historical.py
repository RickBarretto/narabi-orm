"""Queries over the tables and columns visible at a migration step.

Data migrations need the schema at their position in history. A step
written before a rename can still refer to the old table or column name,
even if the application model now uses a different name.
"""

from collections.abc import Awaitable, Generator, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, overload

from ...database import Database, _owned_transaction, _Transaction, identifier
from ...models.timestamps import decode_datetime, encode_datetime
from ..errors import MigrationError
from ..schema import Schema, Table

type _Rows = list[tuple[object, ...]]


@dataclass(slots=True)
class _Step:
    database: Database
    transaction: _Transaction
    readonly: bool
    closed: bool = False

    @overload
    async def execute(self, sql: str, parameters: Sequence[object], *, fetch: Literal[True]) -> _Rows: ...
    @overload
    async def execute(self, sql: str, parameters: Sequence[object], *, fetch: Literal[False] = False) -> int: ...
    async def execute(self, sql: str, parameters: Sequence[object], *, fetch: bool = False) -> _Rows | int:
        if _owned_transaction(self.database._active) is not self.transaction:
            raise MigrationError("Historical queries require their active migration transaction")
        if self.closed:
            raise MigrationError("This historical migration step has ended")
        return await self.database.execute(sql, parameters, fetch=fetch)


@dataclass(frozen=True, slots=True)
class HistoricalRelation:
    _step: _Step
    _table: Table
    _filters: tuple[tuple[str, object], ...] = ()

    def _parameters(self, values: dict[str, object]) -> tuple[object, ...]:
        columns = {column.name: column for column in self._table.columns}
        result = []
        for name, value in values.items():
            if name not in columns:
                raise MigrationError(f"Unknown historical column {self._table.name}.{name}")
            if columns[name].kind == "datetime":
                value = encode_datetime(value, self._step.database.backend)
            result.append(value)
        return tuple(result)

    def _where_sql(self) -> tuple[str, tuple[object, ...]]:
        clauses, parameters = [], []
        for name, value in self._filters:
            if value is None:
                clauses.append(f"{identifier(name)} IS NULL")
            else:
                clauses.append(f"{identifier(name)} = {self._step.database.placeholder}")
                parameters.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return where, tuple(parameters)

    @property
    def _columns_sql(self) -> str:
        return ", ".join(identifier(column.name) for column in self._table.columns)

    def _row(self, values: Sequence[object]) -> dict[str, object]:
        result = {}
        for column, value in zip(self._table.columns, values, strict=True):
            if value is not None:
                if column.kind == "datetime":
                    value = decode_datetime(value)
                elif column.kind == "boolean":
                    value = bool(value)
            result[column.name] = value
        return result

    def _require_write(self) -> None:
        if self._step.readonly:
            raise MigrationError("Verification queries are read-only")

    def where(self, **values: object) -> "HistoricalRelation":
        encoded = self._parameters(values)
        return replace(self, _filters=self._filters + tuple(zip(values, encoded, strict=False)))

    async def all(self) -> list[dict[str, object]]:
        where, params = self._where_sql()
        order = next((identifier(column.name) for column in self._table.columns if column.primary), None)
        order_sql = f" ORDER BY {order}" if order is not None else ""
        rows = await self._step.execute(
            f"SELECT {self._columns_sql} FROM {identifier(self._table.name)}{where}{order_sql}",
            params, fetch=True,
        )
        return [self._row(row) for row in rows]

    def __await__(self) -> Generator[Any, None, list[dict[str, object]]]:
        return self.all().__await__()

    @property
    def exists(self) -> Awaitable[bool]:
        return self._exists()

    async def _exists(self) -> bool:
        where, params = self._where_sql()
        rows = await self._step.execute(
            f"SELECT 1 FROM {identifier(self._table.name)}{where} LIMIT 1", params, fetch=True,
        )
        return bool(rows)

    async def create(self, **values: object) -> dict[str, object]:
        self._require_write()
        if self._filters:
            raise MigrationError("Create rows on a historical table without filters")
        params = self._parameters(values)
        if values:
            fields = ", ".join(map(identifier, values))
            placeholders = ", ".join([self._step.database.placeholder] * len(values))
            inputs = f"({fields}) VALUES ({placeholders})"
        else:
            inputs = "DEFAULT VALUES"
        rows = await self._step.execute(
            f"INSERT INTO {identifier(self._table.name)} {inputs} RETURNING {self._columns_sql}",
            params, fetch=True,
        )
        return self._row(rows[0])

    async def update(self, **values: object) -> int:
        self._require_write()
        if not values:
            return 0
        params = self._parameters(values)
        fields = ", ".join(f"{identifier(name)} = {self._step.database.placeholder}" for name in values)
        where, filters = self._where_sql()
        return await self._step.execute(
            f"UPDATE {identifier(self._table.name)} SET {fields}{where}", params + filters,
        )

    async def delete(self) -> int:
        self._require_write()
        where, params = self._where_sql()
        return await self._step.execute(f"DELETE FROM {identifier(self._table.name)}{where}", params)


class HistoricalQuery:
    """Resolve data operations against a historical schema snapshot."""

    def __init__(self, database: Database, schema: Schema, *, readonly: bool = False) -> None:
        transaction = _owned_transaction(database._active)
        if transaction is None:
            raise MigrationError("Historical queries require an active migration transaction")
        self._step = _Step(database, transaction, readonly)
        self._schema = schema

    def close(self) -> None:
        self._step.closed = True

    def table(self, name: str) -> HistoricalRelation:
        try:
            table = self._schema.table(name)
        except KeyError:
            raise MigrationError(f"Unknown historical table {name!r}") from None
        return HistoricalRelation(self._step, table)

    def __getattr__(self, name: str) -> HistoricalRelation:
        if name.startswith("_"):
            raise AttributeError(name)
        return self.table(name)
