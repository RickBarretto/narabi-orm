"""Fetch records, projections, and scalar values from relations.

A relation can return persistent models, projected data records, or scalar
values. Keep result shaping here so query construction stays independent
of the kind of Python object returned to the caller.
"""

from collections.abc import Callable, Coroutine, Generator, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Generic, TypeVar, cast

import attrs

from ..models.enums import EnumMappingError, enum_ids
from ..models.serialization import from_values
from .expressions import Aggregate, Field

if TYPE_CHECKING:
    from ..database import Database
    from ..models.values import ValueColumns
    from .relation import Relation

S = TypeVar("S")


@attrs.frozen
class _Scalar(Generic[S]):
    """Expose a scalar query by direct await or explicit call.

    Examples
    --------

        >>> import asyncio
        >>> async def fetch():
        ...     return 4
        >>> scalar = _Scalar(fetch)

        >>> asyncio.run(scalar())
        4
    """

    fetch: Callable[[], Coroutine[Any, Any, S]]

    def __await__(self) -> Generator[Any, None, S]:
        """Evaluate the scalar by direct await.

        Examples
        --------

            >>> import asyncio
            >>> async def fetch():
            ...     return 4
            >>> scalar = _Scalar(fetch)

            >>> async def read():
            ...     return await scalar
            >>> asyncio.run(read())
            4
        """
        return self.fetch().__await__()

    def __call__(self) -> Coroutine[Any, Any, S]:
        """Return the coroutine that evaluates the scalar.

        Examples
        --------

            >>> import asyncio
            >>> async def fetch():
            ...     return 4
            >>> scalar = _Scalar(fetch)

            >>> asyncio.run(scalar())
            4
        """
        return self.fetch()


def _decode_row(
    row: Sequence[object], mappings: Iterable[tuple[int, str, Mapping[Any, object]]],
) -> list[object]:
    """Replace persistent enum IDs with the corresponding enum members.

    Examples
    --------

        >>> from enum import Enum
        >>> class Status(Enum):
        ...     READY = "ready"
        >>> result = _decode_row(("Ada", 2, None), [(1, "status", {2: Status.READY}), (2, "previous", {})])
        >>> result == ["Ada", Status.READY, None]
        True
    """
    values = list(row)
    for index, field, members in mappings:
        if (key := values[index]) is not None:
            if key not in members:
                raise EnumMappingError(f"{field}: unknown enum lookup ID {key}")
            values[index] = members[key]
    return values


async def fetch_rows(
    relation: "Relation[Any]", database: "Database", sql: str,
    params: Sequence[object], paths: Iterable[str | None],
) -> list[Sequence[object]]:
    """Load lookup maps and query enum rows through one database operation.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")
        >>> import asyncio
        >>> from unittest.mock import AsyncMock, patch

        >>> query = Entry.where(db=db)
        >>> with patch.object(db, "execute", AsyncMock(return_value=[("Ada",)])) as execute:
        ...     assert asyncio.run(fetch_rows(query, db, 'SELECT "label" FROM entry', [], ("label",))) == [("Ada",)]
        ...     execute.assert_awaited_once_with('SELECT "label" FROM entry', [], fetch=True)
    """
    owners = ((index, relation._field_owner(path)) for index, path in enumerate(paths) if path is not None)
    codecs = [
        (index, model, field) for index, (model, field, _) in owners
        if field in model._record_enum_fields
    ]
    if not codecs:
        return await database.execute(sql, params, fetch=True)
    async with database._operation():
        mappings = []
        for index, model, field in codecs:
            ids = await enum_ids(database, model, field)
            mappings.append((index, field, {key: member for member, key in ids.items()}))
        rows = await database.execute(sql, params, fetch=True)
        return [_decode_row(row, mappings) for row in rows]


async def all_records[T](relation: "Relation[T]") -> list[T]:
    """Fetch the relation or reuse a preloaded collection.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")
        >>> import asyncio
        >>> from unittest.mock import AsyncMock, patch

        >>> with patch.object(db, "execute", AsyncMock(return_value=[(1, "Ada")])):
        ...     records = asyncio.run(all_records(Entry.where(db=db)))
        >>> [(row.id, row.label) for row in records]
        [(1, 'Ada')]
    """
    if relation._groups:
        raise ValueError("Use rows() to fetch grouped results")
    if relation._unbound:
        return []
    prefetched = relation._prefetched_collection()
    if prefetched is not None:
        relation._mark_strict(prefetched)
        return list(prefetched)
    database = relation._query_database()
    sql, params = relation._select(database)
    model = cast(type[Any], relation.model)
    rows = await relation._fetch(database, sql, params, model._record_columns)
    records: list[T] = [model._record_from_row(row, database) for row in rows]
    relation._mark_strict(records)
    for include in relation._includes:
        await include.load(records, database, strict=relation._strict_loading)
    return records


async def project_records[T](relation: "Relation[Any]", target: type[T]) -> list[T]:
    """Fetch just the columns declared by a data record.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")
        >>> import asyncio
        >>> from unittest.mock import AsyncMock, patch

        >>> from narabi import record
        >>> @record
        ... class Label:
        ...     label: str
        >>> with patch.object(db, "execute", AsyncMock(return_value=[("Ada",)])) as execute:
        ...     assert asyncio.run(project_records(Entry.where(db=db), Label)) == [Label("Ada")]
        ...     assert execute.await_args.args[0].startswith('SELECT "label" FROM')
    """
    if relation._groups:
        raise ValueError("Use rows() to fetch grouped results")
    if not isinstance(target, type) or "_record_metadata" not in vars(target) or hasattr(target, "_record_key"):
        raise TypeError("select() expects a non-persistent @record class")
    names = tuple(field.name for field in attrs.fields(cast(type[Any], target)) if field.init)
    value_fields = relation.model._record_value_fields
    mappings = {name: value_fields[name] for name in names if name in value_fields}
    paths = tuple(path for name in names for path in (mappings[name].paths if name in mappings else (name,)))
    columns = ", ".join(map(relation._field, paths)) or "1"
    if relation._unbound:
        return []
    database = relation._query_database()
    sql, params = relation._select(database, columns)
    rows = await relation._fetch(database, sql, params, paths)
    return [from_values(target, _projected_values(paths, row, mappings)) for row in rows]


def _projected_values(
    paths: Iterable[str], row: Sequence[object], mappings: Mapping[str, "ValueColumns"],
) -> dict[str, object]:
    """Reassemble mapped values from a projected row's physical columns.

    Examples
    --------

        >>> _projected_values(("label",), ("Ada",), {})
        {'label': 'Ada'}
    """
    values = dict(zip(paths, row, strict=False))
    for name, mapping in mappings.items():
        values[name] = mapping.load({path: values.pop(path) for path in mapping.paths})
    return values


async def project_rows(
    relation: "Relation[Any]", expressions: Mapping[str, str | Field | Aggregate],
) -> list[dict[str, object]]:
    """Fetch named SQL expressions as dictionaries.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")
        >>> import asyncio
        >>> from unittest.mock import AsyncMock, patch

        >>> with patch.object(db, "execute", AsyncMock(return_value=[("Ada",)])):
        ...     assert asyncio.run(project_rows(Entry.where(db=db), {"name": "label"})) == [{"name": "Ada"}]
    """
    if not expressions:
        raise ValueError("rows() requires at least one named expression")
    operands = tuple(Field(value) if isinstance(value, str) else value for value in expressions.values())
    aggregate_rows = any(isinstance(operand, Aggregate) for operand in operands)
    render = relation._group_operand if relation._groups or aggregate_rows else relation._operand
    columns = ", ".join(map(render, operands))
    if relation._unbound:
        return []
    database = relation._query_database()
    sql, params = relation._select(database, columns, aggregate_rows=aggregate_rows)
    paths = (operand._path if isinstance(operand, Field) else None for operand in operands)
    rows = await relation._fetch(database, sql, params, paths)
    return [dict(zip(expressions, row, strict=False)) for row in rows]


async def exists_rows(relation: "Relation[Any]") -> bool:
    """Test for a matching row without materializing the relation.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")
        >>> import asyncio
        >>> from unittest.mock import AsyncMock, patch

        >>> with patch.object(db, "execute", AsyncMock(return_value=[(1,)])) as execute:
        ...     assert asyncio.run(exists_rows(Entry.where(db=db, label="Ada")))
        ...     assert execute.await_args.args[0].startswith("SELECT EXISTS (SELECT 1 FROM")
    """
    if relation._unbound:
        return False
    prefetched = relation._prefetched_collection()
    if prefetched is not None:
        return bool(prefetched)
    database = relation._query_database()
    sql, params = relation._select(database, "1")
    rows = await database.execute(f"SELECT EXISTS ({sql})", params, fetch=True)
    return bool(rows[0][0])


async def aggregate_rows(relation: "Relation[Any]", expression: str, column: str) -> Any:
    """Apply an aggregate to the compiled query, including its limit and offset.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")
        >>> import asyncio
        >>> from unittest.mock import AsyncMock, patch

        >>> with patch.object(db, "execute", AsyncMock(return_value=[(2,)])) as execute:
        ...     assert asyncio.run(aggregate_rows(Entry.where(db=db).limit(2), "COUNT(*)", "1")) == 2
        ...     assert "LIMIT ?" in execute.await_args.args[0]
        ...     assert execute.await_args.args[1] == [2]
    """
    if relation._unbound:
        return None
    database = relation._query_database()
    if column != "1":
        if relation._joins:
            column += ' AS "_narabi_value"'
            expression = f'{expression}("_narabi_value")'
        else:
            expression = f"{expression}({column})"
    sql, params = relation._select(database, column)
    rows = await database.execute(
        f"SELECT {expression} FROM ({sql}) AS records", params, fetch=True,
    )
    return rows[0][0]
