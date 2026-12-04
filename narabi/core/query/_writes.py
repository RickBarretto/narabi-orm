"""Compile and execute set-based relation updates.

Apply a change to matching rows with one statement. The affected row count
can tell a caller whether a conditional update succeeded, such as when
claiming a job that is still pending.

Warnings
--------
Set-based updates require an explicit predicate. Use instance writes when
each record needs validation or lifecycle hooks.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from ..models.optimistic import version_column
from ..models.timestamps import encode_datetime
from .expressions import Descending, Field, Predicate, _Arithmetic, compile_assignment

if TYPE_CHECKING:
    from ..database import Database
    from .relation import Relation


def validate_update(relation: "Relation[Any]", values: Mapping[str, object]) -> None:
    """Require an explicit filter and reject modifiers that UPDATE cannot apply.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")

        >>> validate_update(Entry.all, {"label": "Ada"})
        Traceback (most recent call last):
        ...
        ValueError: Relation.update() requires an explicit filter
        >>> validate_update(Entry.where(id=1), {"label": "Ada"})
    """
    modifiers = (
        relation._association is not None, relation._joins, relation._groups, relation._having,
        relation.ordering is not None, relation.maximum is not None, relation.offset,
        relation._includes, relation._strict_loading, relation._membership is not None,
    )
    if any(modifiers):
        raise ValueError("Relation.update() requires a filtered table relation without query modifiers")
    if not (relation.filters or relation.expressions):
        raise ValueError("Relation.update() requires an explicit filter")
    if not values:
        raise ValueError("Relation.update() requires at least one assignment")


def _assignments(
    relation: "Relation[Any]", database: "Database", bind: Callable[[object], str], name: str, value: object,
) -> list[str]:
    """Compile one logical assignment, expanding component columns when present.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")

        >>> params = []
        >>> def bind(value):
        ...     params.append(value)
        ...     return "?"
        >>> _assignments(Entry.all, db, bind, "label", "Ada")
        ['"label" = ?']
        >>> params
        ['Ada']
    """
    from ..models.bulk import physical_values

    model = relation.model
    if name not in model._record_fields or name == model._record_key or name in model._record_managed_fields:
        raise ValueError(f"Invalid update field: {name!r}")
    if isinstance(value, (Field, _Arithmetic)):
        return [_expression_assignment(relation, bind, name, value)]
    if isinstance(value, (Predicate, Descending)):
        raise TypeError("Expected a literal or an assignment expression")
    fields = physical_values(model, {name: relation._field_value(name, value)}, database)
    return [f"{relation._field(path)} = {bind(bound)}" for path, bound in fields.items()]


def _expression_assignment(
    relation: "Relation[Any]", bind: Callable[[object], str], name: str, value: Field | _Arithmetic,
) -> str:
    """Render an assignment whose value is a field or arithmetic expression.

    Examples
    --------

        >>> from narabi import Primary, it, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     quantity: int
        >>> _expression_assignment(Entry.all, lambda _: "?", "quantity", it.quantity + 1)
        '"quantity" = ("quantity" + ?)'
    """
    model = relation.model
    if name in model._record_enum_fields:
        raise ValueError("Enum assignments require an enum member")
    if name in model._record_value_fields:
        raise ValueError("Expression assignments require a scalar target field")
    column = relation._field(name)
    expression = compile_assignment(value, relation._field, bind)
    return f"{column} = {expression}"


async def update_relation(
    relation: "Relation[Any]", database: "Database", values: Mapping[str, object], *, now: Callable[[], datetime],
) -> int:
    """Update matching records with one statement and preserve managed fields.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")
        >>> import asyncio
        >>> from datetime import UTC, datetime
        >>> from unittest.mock import AsyncMock, patch

        >>> async def rename():
        ...     now = lambda: datetime(2026, 1, 1, tzinfo=UTC)
        ...     async with db.transaction():
        ...         _ = await db.execute("CREATE TABLE entry (id INTEGER PRIMARY KEY, label TEXT)")
        ...         _ = await Entry.create(db=db, id=1, label="old")
        ...         changed = await update_relation(Entry.where(id=1), db, {"label": "Ada"}, now=now)
        ...         return changed, (await Entry.require(1, db=db)).label
        >>> asyncio.run(rename())
        (1, 'Ada')
    """
    params = []

    def bind(value: object) -> str:
        """Collect assignment and filter parameters in SQL order.

        Examples
        --------

            >>> from narabi import Database, Primary, table
            >>> @table
            ... class Entry:
            ...     id: Primary[int]
            ...     label: str
            >>> db = Database("sqlite", ":memory:")
            >>> import asyncio
            >>> from datetime import UTC, datetime
            >>> from unittest.mock import AsyncMock, patch

            >>> query = Entry.where(id=7)
            >>> with patch.object(db, "execute", AsyncMock(return_value=1)) as execute:
            ...     assert asyncio.run(update_relation(query, db, {"label": "Ada"}, now=lambda: None)) == 1
            ...     execute.assert_awaited_once_with('UPDATE "entry" SET "label" = ? WHERE "id" = ?', ["Ada", 7])
        """
        params.append(value)
        return database.placeholder

    assignments = []
    model = relation.model
    for name, value in values.items():
        assignments.extend(_assignments(relation, database, bind, name, value))
    if "updated_at" in model._record_managed_fields:
        timestamp = bind(encode_datetime(now(), database.backend))
        assignments.append(f"{relation._field('updated_at')} = {timestamp}")
    if (version := version_column(model)) is not None:
        assignments.append(f"{version} = {version} + 1")

    where = relation._where_sql(database, bind)
    sql = f"UPDATE {model._record_table} SET {', '.join(assignments)}{where}"
    return await database.execute(sql, params)
