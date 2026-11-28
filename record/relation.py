"""Lazy queries for persistent models."""

from collections.abc import Generator
from typing import Any, Generic, Self, TypeVar

import attrs

from .database import Database, default_database, identifier
from .expressions import Descending, Field, Predicate, compile_predicate


T = TypeVar("T")


@attrs.frozen
class Relation(Generic[T]):
    """An immutable query that fetches rows when awaited."""

    model: type[T]
    database: Database | None = None
    filters: tuple[tuple[str, object], ...] = ()
    ordering: tuple[str, bool] | None = None
    maximum: int | None = None
    offset: int = 0
    expressions: tuple[Predicate, ...] = ()

    def _field(self, name):
        if name not in self.model._record_fields:
            raise ValueError(f"Unknown field: {name}")
        return identifier(name)

    def where(self, *predicates: Predicate, **values: object) -> Self:
        for name in values:
            self._field(name)
        if any(not isinstance(predicate, Predicate) for predicate in predicates):
            raise TypeError("where() expects query predicates")
        return attrs.evolve(
            self, filters=self.filters + tuple(values.items()),
            expressions=self.expressions + predicates,
        )

    def order_by(self, name: str | Field | Descending, *, descending: bool = False) -> Self:
        if isinstance(name, Descending):
            name, descending = name.field, True
        if isinstance(name, Field):
            name = name.name
        return attrs.evolve(self, ordering=(self._field(name), descending))

    def limit(self, amount: int) -> Self:
        if type(amount) is not int or amount < 0:
            raise ValueError("Limit must be a nonnegative integer")
        return attrs.evolve(self, maximum=amount)

    def __getitem__(self, selection: slice) -> Self:
        if not isinstance(selection, slice):
            raise TypeError("Relations support slicing with start and stop")
        if selection.step is not None and (type(selection.step) is not int or selection.step != 1):
            raise ValueError("Relation slice step must be 1")
        for bound in (selection.start, selection.stop):
            if bound is not None and (type(bound) is not int or bound < 0):
                raise ValueError("Relation slice bounds must be nonnegative integers")
        start = selection.start if selection.start is not None else 0
        stop = selection.stop
        if self.maximum is not None:
            start = min(start, self.maximum)
            stop = self.maximum if stop is None else min(stop, self.maximum)
        maximum = None if stop is None else max(0, stop - start)
        return attrs.evolve(self, offset=self.offset + start, maximum=maximum)

    def _select(self, database: Database):
        names = ", ".join(map(identifier, self.model._record_fields))
        sql = f"SELECT {names} FROM {self.model._record_table}"
        params = []

        def bind(value):
            params.append(value)
            return database.placeholder

        predicates = [
            f"{identifier(name)} IS NULL" if value is None else f"{identifier(name)} = {bind(value)}"
            for name, value in self.filters
        ]
        predicates.extend(
            compile_predicate(expression, self._field, bind, database.backend)
            for expression in self.expressions
        )
        if predicates:
            sql += " WHERE " + " AND ".join(predicates)
        primary = identifier(self.model._record_key)
        name, descending = self.ordering if self.ordering is not None else (primary, False)
        sql += f" ORDER BY {name}" + (" DESC" if descending else " ASC")
        if name != primary:
            sql += f", {primary} ASC"
        if self.maximum is not None:
            sql += f" LIMIT {database.placeholder}"
            params.append(self.maximum)
        elif self.offset and database.backend == "sqlite":
            sql += " LIMIT -1"
        if self.offset:
            sql += f" OFFSET {database.placeholder}"
            params.append(self.offset)
        return sql, params

    def __await__(self) -> Generator[Any, None, list[T]]:
        return self.all().__await__()

    async def all(self) -> list[T]:
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database)
        rows = await database.execute(sql, params, fetch=True)
        return [self.model._record_from_row(row, database) for row in rows]

    async def first(self) -> T | None:
        rows = await self.limit(0 if self.maximum == 0 else 1).all()
        return rows[0] if rows else None

    async def count(self) -> int:
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database)
        rows = await database.execute(
            f"SELECT COUNT(*) FROM ({sql}) AS records", params, fetch=True
        )
        return rows[0][0]
