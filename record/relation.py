"""Lazy queries for persistent models."""

from collections.abc import Callable, Coroutine, Generator
from decimal import Decimal
from typing import Any, Generic, Self, TypeVar

import attrs

from .database import Database, default_database, identifier
from .expressions import Descending, Field, Predicate, compile_predicate
from .references import reference_for
from .scopes import Scope
from .serialization import from_values


T = TypeVar("T")
S = TypeVar("S")
P = TypeVar("P")


@attrs.frozen
class _Scalar(Generic[S]):
    fetch: Callable[[], Coroutine[Any, Any, S]]

    def __await__(self) -> Generator[Any, None, S]:
        return self.fetch().__await__()

    def __call__(self) -> Coroutine[Any, Any, S]:
        return self.fetch()


@attrs.frozen
class _Association:
    parent: Any
    field: str
    key: object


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
    _association: _Association | None = attrs.field(default=None, repr=False, kw_only=True)

    @property
    def _unbound(self) -> bool:
        return self._association is not None and self._association.key is None

    async def create(self, **values: object) -> T:
        """Create a row linked to the saved record that owns this relationship."""
        association = self._association
        if association is None:
            raise TypeError("Relation.create() requires a relationship")
        state = getattr(association.parent, "_record_state", None)
        if self._unbound or state is None or state.key != association.key or state.database is not self.database:
            raise ValueError("Relationship creation requires a saved parent")
        alias = attrs.fields_dict(self.model)[association.field].alias
        if alias in values:
            raise ValueError(f"The relationship sets {alias}")
        return await self.model.create(db=self.database, **{alias: association.key, **values})

    def __getattr__(self, name: str) -> Any:
        model = object.__getattribute__(self, "model")
        for base in model.__mro__:
            if name in vars(base):
                member = vars(base)[name]
                if isinstance(member, Scope):
                    return member.bind(self)
                break
        raise AttributeError(name)

    def _field(self, name):
        columns = self.model._record_columns
        if name in columns:
            return identifier(columns[name])
        if name in columns.values():
            return identifier(name)
        raise ValueError(f"Unknown field: {name}")

    def _field_value(self, name, value):
        reference = reference_for(self.model, name)
        return reference.key(value) if reference is not None else value

    def where(self, *predicates: Predicate, **values: object) -> Self:
        filters = []
        for name, value in values.items():
            self._field(name)
            filters.append((name, self._field_value(name, value)))
        if any(not isinstance(predicate, Predicate) for predicate in predicates):
            raise TypeError("where() expects query predicates")
        return attrs.evolve(
            self, filters=self.filters + tuple(filters),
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

    def _select(self, database: Database, columns: str | None = None):
        if columns is None:
            columns = ", ".join(map(identifier, self.model._record_columns.values()))
        sql = f"SELECT {columns} FROM {self.model._record_table}"
        params = []

        def bind(value):
            params.append(value)
            return database.placeholder

        predicates = [
            f"{self._field(name)} IS NULL" if value is None else f"{self._field(name)} = {bind(value)}"
            for name, value in self.filters
        ]
        predicates.extend(
            compile_predicate(expression, self._field, bind, database.backend, self._field_value)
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
        if self._unbound:
            return []
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database)
        rows = await database.execute(sql, params, fetch=True)
        return [self.model._record_from_row(row, database) for row in rows]

    async def select(self, target: type[P]) -> list[P]:
        """Fetch just the columns declared by a data record."""
        if not isinstance(target, type) or "_record_metadata" not in vars(target) or hasattr(target, "_record_key"):
            raise TypeError("select() expects a non-persistent @record class")
        names = tuple(field.name for field in attrs.fields(target) if field.init)
        columns = ", ".join(map(self._field, names)) or "1"
        if self._unbound:
            return []
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database, columns)
        rows = await database.execute(sql, params, fetch=True)
        return [from_values(target, dict(zip(names, row))) for row in rows]

    async def first(self) -> T | None:
        rows = await self.limit(0 if self.maximum == 0 else 1).all()
        return rows[0] if rows else None

    @property
    def count(self) -> _Scalar[int]:
        return _Scalar(self._count)

    @property
    def exists(self) -> _Scalar[bool]:
        return _Scalar(self._exists)

    async def _count(self) -> int:
        if self._unbound:
            return 0
        return await self._aggregate("COUNT(*)")

    async def _exists(self) -> bool:
        if self._unbound:
            return False
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database, "1")
        rows = await database.execute(f"SELECT EXISTS ({sql})", params, fetch=True)
        return bool(rows[0][0])

    async def avg(self, field: str | Field) -> float | Decimal | None:
        column = self._field(field.name if isinstance(field, Field) else field)
        return await self._aggregate(f"AVG({column})", column)

    async def sum(self, field: str | Field) -> int | float | Decimal | None:
        column = self._field(field.name if isinstance(field, Field) else field)
        return await self._aggregate(f"SUM({column})", column)

    async def _aggregate(self, expression: str, column: str = "1") -> Any:
        if self._unbound:
            return None
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database, column)
        rows = await database.execute(
            f"SELECT {expression} FROM ({sql}) AS records", params, fetch=True,
        )
        return rows[0][0]
