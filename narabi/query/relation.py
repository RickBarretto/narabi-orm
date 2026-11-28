"""Lazy queries for persistent models."""

from collections.abc import Callable, Coroutine, Generator
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Generic, Self, TypeVar

import attrs

from ..database import Database, default_database, identifier
from ..models.serialization import from_values
from ..models.timestamps import encode_datetime
from ..relations.references import cached_relationship, clear_relationship_cache, reference_for
from .expressions import Descending, Field, Predicate, compile_predicate
from .scopes import Scope

if TYPE_CHECKING:
    from ..relations.prefetch import Include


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
    relationship: object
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
    _membership: tuple[str, tuple[object, ...]] | None = attrs.field(default=None, repr=False, kw_only=True)
    _includes: tuple["Include", ...] = ()
    _show_deleted: bool = False

    @property
    def with_deleted(self) -> Self:
        """Include rows hidden by a soft-delete table's default filter."""
        return attrs.evolve(self, show_deleted=True)

    def include(self, *names: str) -> Self:
        """Preload the named direct relationships of the returned rows."""
        from ..relations.prefetch import describe_include

        includes = {item.name: item for item in self._includes}
        for name in names:
            if not isinstance(name, str) or name not in includes:
                item = describe_include(self.model, name)
                includes[item.name] = item
        return attrs.evolve(self, includes=tuple(includes.values()))

    def _prefetched_collection(self) -> tuple[T, ...] | None:
        association = self._association
        if association is None or (
            self._includes or self._show_deleted or self.expressions or self.ordering is not None
            or self.maximum is not None or self.offset
            or self.filters != ((association.field, association.key),)
        ):
            return None
        cached = cached_relationship(association.parent, association.relationship, association.key, self.database)
        return cached.value if cached is not None else None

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
        result = await self.model.create(db=self.database, **{alias: association.key, **values})
        clear_relationship_cache(association.parent)
        return result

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

        def field_parameter(name, value):
            value = self._field_value(name, value)
            if name in self.model._record_managed_fields:
                value = encode_datetime(value, database.backend)
            return value

        predicates = [
            f"{self._field(name)} IS NULL" if value is None
            else f"{self._field(name)} = {bind(field_parameter(name, value))}"
            for name, value in self.filters
        ]
        predicates.extend(
            compile_predicate(expression, self._field, bind, database.backend, field_parameter)
            for expression in self.expressions
        )
        if self._membership is not None:
            name, values = self._membership
            placeholders = ", ".join(map(bind, values))
            predicates.append(f"{self._field(name)} IN ({placeholders})")
        if getattr(self.model, "_record_soft_delete", False) and not self._show_deleted:
            predicates.append(f"{self._field('deleted_at')} IS NULL")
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
        prefetched = self._prefetched_collection()
        if prefetched is not None:
            return list(prefetched)
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database)
        rows = await database.execute(sql, params, fetch=True)
        records = [self.model._record_from_row(row, database) for row in rows]
        for include in self._includes:
            await include.load(records, database)
        return records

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
        prefetched = self._prefetched_collection()
        rows = prefetched if prefetched is not None else await self.limit(0 if self.maximum == 0 else 1).all()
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
        if self._unbound:
            return False
        prefetched = self._prefetched_collection()
        if prefetched is not None:
            return bool(prefetched)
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
