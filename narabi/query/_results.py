"""Fetch records, projections, and scalar values from relations.

Example scenario: relation_queries
"""

from collections.abc import Callable, Coroutine, Generator
from typing import Any, Generic, TypeVar

import attrs

from ..models.enums import EnumMappingError, enum_ids
from ..models.serialization import from_values
from .expressions import Aggregate, Field

S = TypeVar("S")


@attrs.frozen
class _Scalar(Generic[S]):
    """Expose a scalar query by direct await or explicit call.

    Example scenario: relation_queries
    """

    fetch: Callable[[], Coroutine[Any, Any, S]]

    def __await__(self) -> Generator[Any, None, S]:
        """Evaluate the scalar by direct await.

        Example scenario: relation_queries
        """
        return self.fetch().__await__()

    def __call__(self) -> Coroutine[Any, Any, S]:
        """Return the coroutine that evaluates the scalar.

        Example scenario: relation_queries
        """
        return self.fetch()


def _decode_row(row, mappings):
    """Replace persistent enum IDs with the corresponding enum members.

    Example scenario: relation_queries
    """
    values = list(row)
    for index, field, members in mappings:
        if (key := values[index]) is not None:
            if key not in members:
                raise EnumMappingError(f"{field}: unknown enum lookup ID {key}")
            values[index] = members[key]
    return values


async def fetch_rows(relation, database, sql, params, paths):
    """Load lookup maps and query enum rows through one database operation.

    Example scenario: relation_queries
    """
    codecs = []
    for index, path in enumerate(paths):
        if path is None:
            continue
        model, field, _ = relation._field_owner(path)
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
        return [_decode_row(row, mappings) for row in rows]


async def all_records(relation):
    """Fetch the relation or reuse a preloaded collection.

    Example scenario: relation_queries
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
    rows = await relation._fetch(database, sql, params, relation.model._record_columns)
    records = [relation.model._record_from_row(row, database) for row in rows]
    relation._mark_strict(records)
    for include in relation._includes:
        await include.load(records, database, strict=relation._strict_loading)
    return records


async def project_records(relation, target):
    """Fetch just the columns declared by a data record.

    Example scenario: relation_queries
    """
    if relation._groups:
        raise ValueError("Use rows() to fetch grouped results")
    if not isinstance(target, type) or "_record_metadata" not in vars(target) or hasattr(target, "_record_key"):
        raise TypeError("select() expects a non-persistent @record class")
    names = tuple(field.name for field in attrs.fields(target) if field.init)
    mappings = relation.model._record_value_fields
    paths = tuple(path for name in names for path in (mappings[name].paths if name in mappings else (name,)))
    columns = ", ".join(map(relation._field, paths)) or "1"
    if relation._unbound:
        return []
    database = relation._query_database()
    sql, params = relation._select(database, columns)
    rows = await relation._fetch(database, sql, params, paths)
    results = []
    for row in rows:
        values = dict(zip(paths, row, strict=False))
        for name in names:
            if name in mappings:
                mapping = mappings[name]
                values[name] = mapping.load({path: values.pop(path) for path in mapping.paths})
        results.append(from_values(target, values))
    return results


async def project_rows(relation, expressions):
    """Fetch named SQL expressions as dictionaries.

    Example scenario: relation_queries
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


async def exists_rows(relation):
    """Test for a matching row without materializing the relation.

    Example scenario: relation_queries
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


async def aggregate_rows(relation, expression, column):
    """Apply an aggregate to the compiled query, including its limit and offset.

    Example scenario: relation_queries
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
