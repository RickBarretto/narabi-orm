"""Preview SQL for structural changes without executing it."""

from collections.abc import Iterable
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from itertools import groupby
from typing import cast

from .._driver import Driver, Preview, resolve_driver
from ..database import identifier
from ..schema.definitions import _field_sql, _lookup_statements
from .diff import Change
from .generate import _PHASES, destructive, ordered_changes
from .schema import Column, Index, Table


@dataclass(frozen=True, slots=True)
class SQLPreview:
    statements: tuple[str, ...]
    destructive: tuple[Change, ...]
    deferred: tuple[tuple[Change, str], ...]
    notes: tuple[str, ...]

    def __str__(self) -> str:
        lines = ["-- Preview only."]
        for change in self.destructive:
            lines.append(f"-- Destructive change: {change.kind} in {change.table!r}")
        for change, reason in self.deferred:
            lines.append(f"-- Deferred {change.kind} in {change.table!r}: {reason}")
        lines.extend(f"-- {note}" for note in self.notes)
        if self.statements:
            lines.extend(["", *self.statements])
        return "\n".join(lines) + "\n"


def _index_sql(table: str, index: Index, *, name: str) -> str:
    unique = "UNIQUE " if index.unique else ""
    columns = ", ".join(map(identifier, index.fields))
    return f"CREATE {unique}INDEX {identifier(name)} ON {identifier(table)} ({columns});"


def _table_sql(table: Table, driver: Driver) -> tuple[str, ...]:
    fields = [
        *(_field_sql(column._definition(), driver) for column in table.columns),
        *(f"CHECK ({check})" for check in table.checks),
    ]
    definitions = ",\n    ".join(fields)
    return (
        f"CREATE TABLE {identifier(table.name)} (\n    {definitions}\n);",
        *(
            _index_sql(table.name, index, name=index.name or f"{table.name}_idx_{number}")
            for number, index in enumerate(table.indexes, 1)
        ),
    )


def _order_tables(changes: list[Change], *, adding: bool) -> list[Change]:
    definitions = {change.table: change for change in changes}
    graph = TopologicalSorter()
    for name, change in definitions.items():
        table = cast(Table, change.after if adding else change.before)
        graph.add(name, *dict.fromkeys(
            column.references.table
            for column in table.columns
            if column.references is not None
            and column.references.table in definitions
            and column.references.table != name
        ))
    names = tuple(graph.static_order())
    return [definitions[name] for name in (names if adding else reversed(names))]


def _column_sql(change: Change, driver: Driver, table: str) -> Preview | None:
    """Render a column change or report why it needs further planning.

    Examples
    --------

        >>> from narabi.migrations.schema import Column
        >>> change = Change("drop_column", "items", before=Column("code", "text"))
        >>> _column_sql(change, resolve_driver("sqlite"), 'ALTER TABLE "items"')
        ((), 'requires SQLite table rebuild planning')
        >>> _column_sql(change, resolve_driver("postgresql"), 'ALTER TABLE "items"')
        (('ALTER TABLE "items" DROP COLUMN "code";',), None)
    """
    old, new = cast(Column, change.before), cast(Column, change.after)
    match change.kind:
        case "rename_column":
            return (f"{table} RENAME COLUMN {identifier(old.name)} TO {identifier(new.name)};",), None
        case "add_column":
            return _add_column_sql(new, driver, table)
        case "drop_column":
            return driver.preview_drop_column(table, old)
        case "change_column":
            return driver.preview_change_column(table, old, new)


def _add_column_sql(column: Column, driver: Driver, table: str) -> Preview:
    """Render ADD COLUMN if the driver can execute it directly.

    Examples
    --------

        >>> from .schema import Column
        >>> _add_column_sql(Column("code", "text", nullable=True), resolve_driver("postgresql"), 'ALTER TABLE "items"')
        (('ALTER TABLE "items" ADD COLUMN "code" TEXT;',), None)
    """
    if (reason := driver.preview_add_column(column)) is not None:
        return (), reason
    return (f"{table} ADD COLUMN {_field_sql(column._definition(), driver)};",), None


def _sql(change: Change, driver: Driver) -> Preview:
    name = identifier(change.table)
    table = f"ALTER TABLE {name}"
    match change.kind:
        case "add_table":
            new = cast(Table, change.after)
            return (*_table_sql(new, driver), *_lookup_statements(new.name, new.lookup or ())), None
        case "drop_table":
            return (f"DROP TABLE {name};",), None
        case "rename_column" | "add_column" | "drop_column" | "change_column":
            return cast(Preview, _column_sql(change, driver, table))
    return _auxiliary_sql(change, driver, table)


def _auxiliary_sql(change: Change, driver: Driver, table: str) -> Preview:
    """Render native index and check operations when a dialect permits it.

    Examples
    --------

        >>> _auxiliary_sql(Change("drop_check", "items"), None, 'ALTER TABLE "items"')
        ((), 'requires finding or rebuilding the existing check constraint')
    """
    match change.kind:
        case "drop_index" | "change_index":
            return (f"DROP INDEX {identifier(cast(str, cast(Index, change.before).name))};",), None
        case "add_index":
            new = cast(Index, change.after)
            return (_index_sql(change.table, new, name=cast(str, new.name)),), None
        case "drop_check":
            return (), "requires finding or rebuilding the existing check constraint"
        case "add_check":
            return driver.preview_add_check(table, cast(str, change.after))
    raise ValueError(f"Unsupported migration change {change.kind!r}")


def _phase_changes(phase: int, changes: list[Change]) -> list[Change]:
    """Order table additions and removals by their references.

    Examples
    --------

        >>> _phase_changes(_PHASES["add_column"], [])
        []
    """
    if phase in (_PHASES["add_table"], _PHASES["drop_table"]):
        return _order_tables(changes, adding=phase == _PHASES["add_table"])
    return changes


def _review_change(change: Change, reviews: list[str]) -> None:
    """Flag required columns that may need to be backfilled.

    Examples
    --------

        >>> from .schema import Column
        >>> reviews = []
        >>> _review_change(Change("add_column", "items", after=Column("code", "text")), reviews)
        >>> reviews
        ["Required column 'items'.'code' may need a backfill."]
    """
    column = cast(Column, change.after)
    if change.kind == "add_column" and not column.nullable and column.default is None:
        reviews.append(f"Required column {change.table!r}.{column.name!r} may need a backfill.")


def preview_sql(changes: Iterable[Change], dialect: str) -> SQLPreview:
    """Preview native statements and identify changes still requiring planning."""
    driver = resolve_driver(dialect, kind="dialect")
    steps = ordered_changes(changes)
    statements, blocked, reviews = [], [], []
    for phase, group in groupby(steps, key=lambda change: _PHASES[change.kind]):
        changes_in_phase = list(group)
        try:
            changes_in_phase = _phase_changes(phase, changes_in_phase)
        except CycleError:
            blocked.extend((change, "cyclic table references require separate planning") for change in changes_in_phase)
            continue
        for change in changes_in_phase:
            sql, reason = _sql(change, driver)
            statements.extend(sql)
            if reason is not None:
                blocked.append((change, reason))
            _review_change(change, reviews)
    return SQLPreview(
        tuple(statements), tuple(change for change in steps if destructive(change)),
        tuple(blocked), tuple(reviews),
    )
