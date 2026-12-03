"""Lazy queries for persistent models."""

from collections.abc import Callable, Coroutine, Generator
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Generic, Self, TypeVar

import attrs

from ..database import Database, default_database, identifier
from ..models.optimistic import VERSION, version_column
from ..models.enums import EnumMappingError, bind_enum, enum_ids
from ..models.serialization import from_values
from ..models.timestamps import encode_datetime, utc_now
from ..relations.references import cached_relationship, clear_relationship_cache, reference_for, require_lazy_loading
from .expressions import (
    Aggregate, Descending, Field, Operand, Predicate,
    _Arithmetic, _as_field, compile_assignment, compile_predicate,
)
from .scopes import Scope

if TYPE_CHECKING:
    from ..relations.prefetch import Include
    from ..relations.relationships import HasMany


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
    relationship: "HasMany"
    field: str
    key: object


@attrs.frozen
class _Through:
    model: type
    source: str
    target: str


@attrs.frozen
class _Join:
    name: str
    target: type
    source_field: str
    target_field: str
    kind: str
    through: _Through | None = None


_LINK = "@link"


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
            self._includes or any(join.name != _LINK for join in self._joins)
            or self._groups or self._show_deleted
            or self.expressions or self.ordering is not None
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
        if association.field.startswith(f"{_LINK}."):
            raise TypeError("Create the link through its model")
        state = getattr(association.parent, "_record_state", None)
        if self._unbound or state is None or state.key != association.key or state.database is not self.database:
            raise ValueError("Relationship creation requires a saved parent")
        alias = attrs.fields_dict(self.model)[association.field].alias
        if alias in values:
            raise ValueError(f"The relationship sets {alias}")
        result = await self.model.create(db=self.database, **{alias: association.key, **values})
        clear_relationship_cache(association.parent)
        return result

    async def update(self, **values: object) -> int:
        """Update matching rows in one statement and return the affected count."""
        from ..models.bulk import physical_values

        if (
            self._association is not None or self._joins or self._groups or self._having
            or self.ordering is not None or self.maximum is not None or self.offset
            or self._includes or self._strict_loading or self._membership is not None
        ):
            raise ValueError("Relation.update() requires a filtered table relation without query modifiers")
        if not (self.filters or self.expressions):
            raise ValueError("Relation.update() requires an explicit filter")
        if not values:
            raise ValueError("Relation.update() requires at least one assignment")

        database = self.database if self.database is not None else default_database()
        params = []

        def bind(value):
            params.append(value)
            return database.placeholder

        assignments = []
        model = self.model
        managed = model._record_managed_fields
        for name, value in values.items():
            if name not in model._record_fields or name == model._record_key or name in managed:
                raise ValueError(f"Invalid update field: {name!r}")
            if isinstance(value, (Field, _Arithmetic)):
                if name in model._record_enum_fields:
                    raise ValueError("Enum assignments require an enum member")
                if name in model._record_value_fields:
                    raise ValueError("Expression assignments require a scalar target field")
                assignments.append(f"{self._field(name)} = {compile_assignment(value, self._field, bind)}")
            else:
                if isinstance(value, (Predicate, Descending)):
                    raise TypeError("Expected a literal or an assignment expression")
                fields = physical_values(model, {name: self._field_value(name, value)}, database)
                assignments.extend(f"{self._field(path)} = {bind(bound)}" for path, bound in fields.items())
        if "updated_at" in managed:
            timestamp = bind(encode_datetime(utc_now(), database.backend))
            assignments.append(f"{self._field('updated_at')} = {timestamp}")

        if (version := version_column(model)) is not None:
            assignments.append(f"{version} = {version} + 1")

        where = self._where_sql(database, bind)
        sql = f"UPDATE {model._record_table} SET {', '.join(assignments)}{where}"
        return await database.execute(sql, params)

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
        from ..relations.relationships import describe_join

        if kind not in ("inner", "left"):
            raise ValueError("Join kind must be 'inner' or 'left'")
        joins = {join.name: join for join in self._joins}
        for name in names:
            if not isinstance(name, str):
                raise TypeError("join() expects relationship names")
            if name in joins:
                if joins[name].kind != kind:
                    raise ValueError(f"Conflicting join kinds for {name!r}")
                continue
            target, source_field, target_field, through = describe_join(self.model, name)
            joins[name] = _Join(name, target, source_field, target_field, kind, through)
        return attrs.evolve(self, joins=tuple(joins.values()))

    def _through(self, link: _Through) -> Self:
        join = _Join(_LINK, link.model, self.model._record_key, link.target, "inner")
        return attrs.evolve(self, joins=(join,))

    async def _through_records(self, link: _Through, keys, database: Database):
        field = f"{_LINK}.{link.source}"
        relation = attrs.evolve(self._through(link), membership=(field, keys))
        columns = ", ".join(map(relation._field, (field, *self.model._record_columns)))
        sql, params = relation._select(database, columns)
        rows = await relation._fetch(database, sql, params, (field, *self.model._record_columns))
        return [(key, self.model._record_from_row(row, database)) for key, *row in rows]

    def _field_owner(self, path):
        association, dot, name = path.partition(".")
        if (
            not dot or association in self.model._record_value_fields
            or path in self.model._record_columns.values()
        ):
            return self.model, path, "_narabi_root" if self._joins else None
        for index, join in enumerate(self._joins):
            if join.name == association:
                return join.target, name, f"_narabi_join_{index}"
        raise ValueError(f"Unknown joined association: {association}")

    def _field(self, path):
        model, name, alias = self._field_owner(path)
        columns = model._record_columns
        if name in columns:
            name = columns[name]
        elif name not in columns.values():
            raise ValueError(f"Unknown field: {path}")
        column = identifier(name)
        return f"{identifier(alias)}.{column}" if alias else column

    def _operand(self, operand: Operand, *, aggregates: bool = False) -> str:
        if isinstance(operand, Field):
            return self._field(operand._path)
        if isinstance(operand, Aggregate) and aggregates:
            if operand._function not in ("COUNT", "SUM", "AVG"):
                raise ValueError("Unknown aggregate function")
            column = self._field(operand._field._path) if operand._field is not None else "*"
            return f"{operand._function}({column})"
        raise ValueError("Aggregate expressions require rows(), grouped ordering, or HAVING")

    def _field_value(self, name, value):
        model, name, _ = self._field_owner(name)
        reference = reference_for(model, name)
        if reference is None and name in model._record_columns.values():
            name = next(path for path, column in model._record_columns.items() if column == name)
            reference = model._record_references.get(name)
        return reference.key(value) if reference is not None else value

    def _value_columns(self, path):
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
            name, descending = name.field, True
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

    def _select(self, database: Database, columns: str | None = None, *, aggregate_rows=False, generic_plan=False):
        if self._association is not None:
            require_lazy_loading(self._association.parent, self._association.relationship.name)
        if columns is None:
            columns = ", ".join(map(self._field, self.model._record_columns))
        sql = f"SELECT {columns} FROM {self.model._record_table}"
        if self._joins:
            sql += ' AS "_narabi_root"'
        join_keys = []
        for index, join in enumerate(self._joins):
            alias = identifier(f"_narabi_join_{index}")
            source = self._field(join.source_field)
            target = self._field(f"{join.name}.{join.target_field}")
            target_table = f"{join.target._record_table} AS {alias}"
            target_deleted = self._visible_join(join.target, alias)
            if join.through is None:
                condition = f"{source} = {target}{target_deleted}"
            else:
                link = join.through
                link_alias = identifier(f"_narabi_link_{index}")
                link_source = identifier(link.model._record_columns[link.source])
                link_target = identifier(link.model._record_columns[link.target])
                link_table = f"{link.model._record_table} AS {link_alias}"
                target_table = (
                    f"({link_table} INNER JOIN {target_table} "
                    f"ON {link_alias}.{link_target} = {target}{target_deleted})"
                )
                condition = f"{source} = {link_alias}.{link_source}{self._visible_join(link.model, link_alias)}"
                join_keys.append(f"{link_alias}.{identifier(link.model._record_columns[link.model._record_key])}")
            sql += f" {join.kind.upper()} JOIN {target_table} ON {condition}"
            join_keys.append(self._field(f"{join.name}.{join.target._record_key}"))
        params = []

        def bind(value):
            params.append(value)
            return f"${len(params)}" if generic_plan else database.placeholder

        sql += self._where_sql(database, bind)
        group_columns = tuple(dict.fromkeys(map(self._field, self._groups)))
        if group_columns:
            sql += " GROUP BY " + ", ".join(group_columns)
        if self._having:
            sql += " HAVING " + " AND ".join(
                compile_predicate(expression, self._group_operand, bind, database.backend,
                                  lambda name, value: self._field_parameter(database, name, value),
                                  self._group_value_comparison)
                for expression in self._having
            )
        ordering = []
        explicit = None
        if self.ordering is not None:
            operand, descending = self.ordering
            if group_columns or aggregate_rows:
                explicit = self._group_operand(operand)
            else:
                explicit = self._operand(operand)
            ordering.append(f"{explicit} " + ("DESC" if descending else "ASC"))
        defaults = group_columns
        if not group_columns and not aggregate_rows:
            defaults = (self._field(self.model._record_key), *join_keys)
        ordering.extend(f"{name} ASC" for name in defaults if name != explicit)
        if ordering:
            sql += " ORDER BY " + ", ".join(ordering)
        if self.maximum is not None:
            sql += f" LIMIT {bind(self.maximum)}"
        elif self.offset and database.backend == "sqlite":
            sql += " LIMIT -1"
        if self.offset:
            sql += f" OFFSET {bind(self.offset)}"
        return sql, params

    def _field_parameter(self, database, name, value):
        value = self._field_value(name, value)
        model, field, _ = self._field_owner(name)
        if field in model._record_columns.values() and field not in model._record_columns:
            field = next(path for path, column in model._record_columns.items() if column == field)
        parent, dot, component = field.partition(".")
        if dot and parent in model._record_value_fields:
            return model._record_value_fields[parent].unpack_component(component, value, database.backend)
        if field != VERSION and field in model._record_managed_fields:
            value = encode_datetime(value, database.backend)
        return bind_enum(model, field, value)

    def _where_sql(self, database, bind):
        def field_parameter(name, value):
            return self._field_parameter(database, name, value)

        def compare_value(path, operator, value):
            model, name, _ = self._field_owner(path)
            if name not in model._record_columns:
                name = next((logical for logical, physical in model._record_columns.items() if physical == name), name)
            enum = model._record_enum_fields.get(name)
            if enum is not None:
                if operator not in ("=", "<>") or isinstance(value, Operand):
                    raise ValueError("Enum filters require equality or inequality with a member or None")
                if value is None:
                    return None
                parameter = bind(bind_enum(model, name, value, lookup_name=True))
                lookup = identifier(enum._record_enum.table)
                return f"{self._field(path)} {operator} (SELECT id FROM {lookup} WHERE name = {parameter})"
            mapping = self._value_columns(path)
            if mapping is None:
                return None
            if operator not in ("=", "<>") or isinstance(value, Operand):
                raise ValueError("Whole-value predicates require equality or inequality with a value or None")
            qualifier = path[:-len(mapping.name)]
            if value is None:
                parts = [f"{self._field(qualifier + name)} IS NULL" for name in mapping.paths]
            else:
                parts = [
                    f"{self._field(qualifier + name)} = {bind(component)}"
                    for name, component in mapping.unpack(value, database.backend).items()
                ]
            combined = "(" + " AND ".join(parts) + ")"
            return combined if operator == "=" else f"NOT {combined}"

        predicates = []
        for name, value in self.filters:
            expanded = compare_value(name, "=", value)
            if expanded is not None:
                predicates.append(expanded)
            elif value is None:
                predicates.append(f"{self._field(name)} IS NULL")
            else:
                predicates.append(f"{self._field(name)} = {bind(field_parameter(name, value))}")
        predicates.extend(
            compile_predicate(expression, self._operand, bind, database.backend, field_parameter, compare_value)
            for expression in self.expressions
        )
        if self._membership is not None:
            name, values = self._membership
            placeholders = ", ".join(map(bind, values))
            predicates.append(f"{self._field(name)} IN ({placeholders})")
        if getattr(self.model, "_record_soft_delete", False) and not self._show_deleted:
            predicates.append(f"{self._field('deleted_at')} IS NULL")
        return " WHERE " + " AND ".join(predicates) if predicates else ""

    def _visible_join(self, model, alias):
        if getattr(model, "_record_soft_delete", False) and not self._show_deleted:
            return f" AND {alias}.{identifier(model._record_columns['deleted_at'])} IS NULL"
        return ""

    def _group_operand(self, operand: Operand) -> str:
        sql = self._operand(operand, aggregates=True)
        if isinstance(operand, Field) and sql not in map(self._field, self._groups):
            raise ValueError(f"Field must appear in group_by(): {operand._path}")
        return sql

    def _group_value_comparison(self, path, operator, value):
        if self._value_columns(path) is not None:
            raise ValueError("Use component predicates in having()")
        return None

    def _inspection_query(self, *, explain=False):
        if self._groups:
            raise ValueError("Grouped relations require a rows() projection")
        if self._unbound:
            raise ValueError("An unbound relation has no SQL query")
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database, generic_plan=explain and database.backend == "postgresql")
        return database, sql, params

    def to_sql(self) -> str:
        """Return the relation's SELECT with backend placeholders."""
        _, sql, _ = self._inspection_query()
        return sql

    async def explain(self):
        """Return the estimated plan. PostgreSQL requires version 16 or newer."""
        database, sql, params = self._inspection_query(explain=True)
        if database.backend == "postgresql":
            return await database.execute(f"EXPLAIN (GENERIC_PLAN TRUE) {sql}", fetch=True)
        return await database.execute(f"EXPLAIN QUERY PLAN {sql}", params, fetch=True)

    def __await__(self) -> Generator[Any, None, list[T]]:
        return self.all().__await__()

    def _mark_strict(self, records):
        if self._strict_loading:
            for record in records:
                record._record_strict_loading = True

    async def _fetch(self, database, sql, params, paths):
        codecs = []
        for index, path in enumerate(paths):
            if path is None:
                continue
            model, field, _ = self._field_owner(path)
            if field in model._record_enum_fields:
                codecs.append((index, model, field))
        if not codecs:
            return await database.execute(sql, params, fetch=True)
        async with database._operation():
            mappings = []
            for index, model, field in codecs:
                ids = await enum_ids(database, model, field)
                mappings.append((index, field, {key: member for member, key in ids.items()}))
            rows = await database.execute(sql, params, fetch=True)
            result = []
            for row in rows:
                values = list(row)
                for index, field, members in mappings:
                    if (key := values[index]) is not None:
                        if key not in members:
                            raise EnumMappingError(f"{field}: unknown enum lookup ID {key}")
                        values[index] = members[key]
                result.append(values)
            return result

    async def all(self) -> list[T]:
        if self._groups:
            raise ValueError("Use rows() to fetch grouped results")
        if self._unbound:
            return []
        prefetched = self._prefetched_collection()
        if prefetched is not None:
            self._mark_strict(prefetched)
            return list(prefetched)
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database)
        rows = await self._fetch(database, sql, params, self.model._record_columns)
        records = [self.model._record_from_row(row, database) for row in rows]
        self._mark_strict(records)
        for include in self._includes:
            await include.load(records, database, strict=self._strict_loading)
        return records

    async def select(self, target: type[P]) -> list[P]:
        """Fetch just the columns declared by a data record."""
        if self._groups:
            raise ValueError("Use rows() to fetch grouped results")
        if not isinstance(target, type) or "_record_metadata" not in vars(target) or hasattr(target, "_record_key"):
            raise TypeError("select() expects a non-persistent @record class")
        names = tuple(field.name for field in attrs.fields(target) if field.init)
        mappings = self.model._record_value_fields
        paths = tuple(path for name in names for path in (mappings[name].paths if name in mappings else (name,)))
        columns = ", ".join(map(self._field, paths)) or "1"
        if self._unbound:
            return []
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database, columns)
        rows = await self._fetch(database, sql, params, paths)
        results = []
        for row in rows:
            values = dict(zip(paths, row))
            for name in names:
                if name in mappings:
                    mapping = mappings[name]
                    values[name] = mapping.load({path: values.pop(path) for path in mapping.paths})
            results.append(from_values(target, values))
        return results

    async def rows(self, **expressions: str | Field | Aggregate) -> list[dict[str, Any]]:
        """Fetch named SQL expressions as dictionaries."""
        if not expressions:
            raise ValueError("rows() requires at least one named expression")
        operands = tuple(Field(value) if isinstance(value, str) else value for value in expressions.values())
        aggregate_rows = any(isinstance(operand, Aggregate) for operand in operands)
        render = self._group_operand if self._groups or aggregate_rows else self._operand
        columns = ", ".join(map(render, operands))
        if self._unbound:
            return []
        database = self.database if self.database is not None else default_database()
        sql, params = self._select(database, columns, aggregate_rows=aggregate_rows)
        paths = (operand._path if isinstance(operand, Field) else None for operand in operands)
        rows = await self._fetch(database, sql, params, paths)
        return [dict(zip(expressions, row)) for row in rows]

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
        if self._unbound:
            return None
        database = self.database if self.database is not None else default_database()
        if column != "1":
            if self._joins:
                column += ' AS "_narabi_value"'
                expression = f'{expression}("_narabi_value")'
            else:
                expression = f"{expression}({column})"
        sql, params = self._select(database, column)
        rows = await database.execute(
            f"SELECT {expression} FROM ({sql}) AS records", params, fetch=True,
        )
        return rows[0][0]
