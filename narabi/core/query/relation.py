"""Lazy queries for persistent models.

A relation describes a query that can be shared and composed before it is
executed. Adding a filter or an ordering creates a new relation. The driver
is selected when Narabi compiles the relation for an operation.
"""

from collections.abc import Callable, Generator, Iterable, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Generic, Protocol, Self, TypeVar, cast

import attrs

from ..database import Database, default_database
from ..models.timestamps import utc_now
from ..relations.references import require_lazy_loading
from . import _associations, _results, _sql
from ._associations import _LINK, _Association, _Join, _Through
from ._results import _Scalar
from ._writes import update_relation, validate_update
from .expressions import Aggregate, Descending, Field, Operand, Predicate, _as_field
from .scopes import Scope

if TYPE_CHECKING:
    from ..models.values import ValueColumns
    from ..relations.prefetch import Include
    from ..relations.relationships import HasMany


T = TypeVar("T")
P = TypeVar("P")


class _KeyedModel(Protocol):
    _record_key: str


@attrs.frozen
class Relation(Generic[T]):
    """An immutable query that fetches rows when awaited."""

    model: type[T]
    database: Database | None = None
    filters: tuple[tuple[str, object], ...] = ()
    ordering: tuple[Operand, bool] | None = None
    maximum: int | None = None
    offset: int = 0
    expressions: tuple[Predicate, ...] = ()
    _association: _Association | None = attrs.field(default=None, repr=False, kw_only=True)
    _membership: tuple[str, tuple[object, ...]] | None = attrs.field(default=None, repr=False, kw_only=True)
    _includes: tuple["Include", ...] = ()
    _show_deleted: bool = False
    _joins: tuple[_Join, ...] = ()
    _groups: tuple[str, ...] = ()
    _having: tuple[Predicate, ...] = ()
    _strict_loading: bool = False

    def strict_loading(self) -> Self:
        """Require eager loading for associations on the returned records."""
        return attrs.evolve(self, strict_loading=True)

    @property
    def with_deleted(self) -> Self:
        """Include rows hidden by a soft-delete table's default filter."""
        return attrs.evolve(self, show_deleted=True)

    def include(self, *names: str) -> Self:
        """Preload the named relationships of the returned rows."""
        return _associations.include_relations(self, *names)

    def _prefetched_collection(self) -> tuple[T, ...] | None:
        return _associations.prefetched_collection(self)

    @property
    def _unbound(self) -> bool:
        return self._association is not None and self._association.key is None

    async def create(self, **values: object) -> T:
        """Create a row linked to the saved record that owns this relationship."""
        return await _associations.create_related(self, values)

    async def update(self, **values: object) -> int:
        """Update matching rows in one statement and return the affected count."""
        validate_update(self, values)
        database = self._query_database()
        return await update_relation(self, database, values, now=utc_now)

    def __getattr__(self, name: str) -> Any:
        model = object.__getattribute__(self, "model")
        for base in model.__mro__:
            if name in vars(base):
                member = vars(base)[name]
                if isinstance(member, Scope):
                    return member.bind(self)
                break
        raise AttributeError(name)

    def join(self, *names: str, kind: str = "inner") -> Self:
        """Join associations so their fields can be used in queries."""
        return _associations.join_relations(self, *names, kind=kind)

    def _through(self, link: _Through) -> Self:
        model = cast("_KeyedModel", self.model)
        join = _Join(_LINK, link.model, model._record_key, link.target, "inner")
        return attrs.evolve(self, joins=(join,))

    async def _through_records(
        self, link: _Through, keys: tuple[object, ...], database: Database,
    ) -> list[tuple[object, T]]:
        return await _associations.through_records(self, link, keys, database)

    def _field_owner(self, path: str) -> tuple[type[Any], str, str | None]:
        return _sql.field_owner(self, path)

    def _field(self, path: str) -> str:
        return _sql.field_sql(self, path)

    def _operand(self, operand: Operand, *, aggregates: bool = False) -> str:
        return _sql.operand_sql(self, operand, aggregates=aggregates)

    def _field_value(self, name: str, value: object) -> object:
        return _sql.field_value(self, name, value)

    def _value_columns(self, path: str) -> "ValueColumns | None":
        model, name, _ = self._field_owner(path)
        return model._record_value_fields.get(name)

    def where(self, *predicates: Predicate, **values: object) -> Self:
        filters = []
        for name, value in values.items():
            if self._value_columns(name) is None:
                self._field(name)
                value = self._field_value(name, value)
            filters.append((name, value))
        if any(not isinstance(predicate, Predicate) for predicate in predicates):
            raise TypeError("where() expects query predicates")
        return attrs.evolve(
            self, filters=self.filters + tuple(filters),
            expressions=self.expressions + predicates,
        )

    def order_by(self, name: str | Field | Aggregate | Descending, *, descending: bool = False) -> Self:
        if isinstance(name, Descending):
            operand, descending = name.field, True
        else:
            operand = Field(name) if isinstance(name, str) else name
        self._operand(operand, aggregates=True)
        return attrs.evolve(self, ordering=(operand, descending))

    def group_by(self, *fields: str | Field) -> Self:
        """Group rows by the given fields."""
        groups = (*self._groups, *(_as_field(field)._path for field in fields))
        for name in groups:
            self._field(name)
        return attrs.evolve(self, groups=tuple(dict.fromkeys(groups)))

    def having(self, *predicates: Predicate) -> Self:
        """Filter groups after aggregation."""
        if not self._groups:
            raise ValueError("having() requires group_by()")
        if any(not isinstance(predicate, Predicate) for predicate in predicates):
            raise TypeError("having() expects query predicates")
        return attrs.evolve(self, having=self._having + predicates)

    def limit(self, amount: int) -> Self:
        if type(amount) is not int or amount < 0:
            raise ValueError("Limit must be a nonnegative integer")
        return attrs.evolve(self, maximum=amount)

    def __getitem__(self, selection: slice) -> Self:
        if not isinstance(selection, slice):
            raise TypeError("Relations support slicing with start and stop")
        if selection.step is not None and (type(selection.step) is not int or selection.step != 1):
            raise ValueError("Relation slice step must be 1")
        if any(bound is not None and (type(bound) is not int or bound < 0) for bound in (selection.start, selection.stop)):
            raise ValueError("Relation slice bounds must be nonnegative integers")
        start = selection.start if selection.start is not None else 0
        stop = selection.stop
        if self.maximum is not None:
            start = min(start, self.maximum)
            stop = self.maximum if stop is None else min(stop, self.maximum)
        maximum = None if stop is None else max(0, stop - start)
        return attrs.evolve(self, offset=self.offset + start, maximum=maximum)

    def _select(
        self, database: Database, columns: str | None = None,
        *, aggregate_rows: bool = False, generic_plan: bool = False,
    ) -> tuple[str, list[object]]:
        if self._association is not None:
            require_lazy_loading(self._association.parent, cast("HasMany", self._association.relationship).name)
        return _sql.select_sql(self, database, columns, aggregate_rows=aggregate_rows, generic_plan=generic_plan)

    def _field_parameter(self, database: Database, name: str, value: object) -> object:
        return _sql.field_parameter(self, database, name, value)

    def _where_sql(self, database: Database, bind: Callable[[object], str]) -> str:
        return _sql.where_sql(self, database, bind)

    def _visible_join(self, model: type[Any], alias: str) -> str:
        return _sql.visible_join(self, model, alias)

    def _group_operand(self, operand: Operand) -> str:
        sql = self._operand(operand, aggregates=True)
        if isinstance(operand, Field) and sql not in map(self._field, self._groups):
            raise ValueError(f"Field must appear in group_by(): {operand._path}")
        return sql

    def _group_value_comparison(self, path: str, operator: str, value: object) -> None:
        if self._value_columns(path) is not None:
            raise ValueError("Use component predicates in having()")

    def _query_database(self) -> Database:
        """Use the bound database or resolve the current default at execution time.

        Examples
        --------

            >>> from unittest.mock import patch
            >>> db = Database("sqlite", ":memory:")
            >>> Relation(object, database=db)._query_database() is db
            True
            >>> with patch("narabi.core.query.relation.default_database", return_value=db):
            ...     assert Relation(object)._query_database() is db
        """
        return self.database if self.database is not None else default_database()

    def _inspection_query(self, *, explain: bool = False) -> tuple[Database, str, list[object]]:
        if self._groups:
            raise ValueError("Grouped relations require a rows() projection")
        if self._unbound:
            raise ValueError("An unbound relation has no SQL query")
        database = self._query_database()
        sql, params = self._select(database, generic_plan=explain and database._driver.generic_plan)
        return database, sql, params

    def to_sql(self) -> str:
        """Return the relation's SELECT with backend placeholders."""
        _, sql, _ = self._inspection_query()
        return sql

    async def explain(self) -> list[tuple[object, ...]]:
        """Return the estimated plan. PostgreSQL requires version 16 or newer."""
        database, sql, params = self._inspection_query(explain=True)
        return await database._driver.explain(database, sql, params)

    def __await__(self) -> Generator[Any, None, list[T]]:
        return self.all().__await__()

    def _mark_strict(self, records: Iterable[T]) -> None:
        if self._strict_loading:
            for record in records:
                cast(Any, record)._record_strict_loading = True

    async def _fetch(
        self, database: Database, sql: str, params: Sequence[object], paths: Iterable[str | None],
    ) -> list[Sequence[object]]:
        return await _results.fetch_rows(self, database, sql, params, paths)

    async def all(self) -> list[T]:
        return await _results.all_records(self)

    async def select(self, target: type[P]) -> list[P]:
        """Fetch just the columns declared by a data record."""
        return await _results.project_records(self, target)

    async def rows(self, **expressions: str | Field | Aggregate) -> list[dict[str, Any]]:
        """Fetch named SQL expressions as dictionaries."""
        return await _results.project_rows(self, expressions)

    async def first(self) -> T | None:
        prefetched = self._prefetched_collection()
        if prefetched is not None:
            rows = prefetched[:1]
            self._mark_strict(rows)
        else:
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
        prefetched = self._prefetched_collection()
        return len(prefetched) if prefetched is not None else await self._aggregate("COUNT(*)")

    async def _exists(self) -> bool:
        return await _results.exists_rows(self)

    async def avg(self, field: str | Field) -> float | Decimal | None:
        if self._groups:
            raise ValueError("Use rows() to fetch grouped aggregates")
        column = self._field(_as_field(field)._path)
        return await self._aggregate("AVG", column)

    async def sum(self, field: str | Field) -> int | float | Decimal | None:
        if self._groups:
            raise ValueError("Use rows() to fetch grouped aggregates")
        column = self._field(_as_field(field)._path)
        return await self._aggregate("SUM", column)

    async def _aggregate(self, expression: str, column: str = "1") -> Any:
        return await _results.aggregate_rows(self, expression, column)
