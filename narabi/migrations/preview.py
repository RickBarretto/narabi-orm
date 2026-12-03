"""Preview SQL for structural changes without executing it."""

from collections.abc import Iterable
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from itertools import groupby

from ..database import identifier
from ..schema import _field_sql, _lookup_statements
from .diff import Change
from .generate import _PHASES, destructive, ordered_changes
from .schema import Index, Table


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


def _table_sql(table: Table, dialect: str) -> tuple[str, ...]:
    fields = [
        *(_field_sql(column._definition(), dialect) for column in table.columns),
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
        table = change.after if adding else change.before
        graph.add(name, *dict.fromkeys(
            column.references.table
            for column in table.columns
            if column.references is not None
            and column.references.table in definitions
            and column.references.table != name
        ))
    names = tuple(graph.static_order())
    return [definitions[name] for name in (names if adding else reversed(names))]


def _postgres_column_changes(table, old, new):
    column = identifier(new.name)
    if (
        old.primary != new.primary or old.auto_increment != new.auto_increment
        or old.references != new.references or (old.unique and not new.unique)
    ):
        return (), "requires planning identity or database constraint changes"
    statements = []
    if old.default is not None and new.default is None:
        statements.append(f"{table} ALTER COLUMN {column} DROP DEFAULT;")
    if old.kind != new.kind:
        sql_type = "TIMESTAMPTZ" if new.kind == "datetime" else new.kind.upper()
        statements.append(f"{table} ALTER COLUMN {column} TYPE {sql_type};")
    if old.nullable != new.nullable:
        action = "DROP" if new.nullable else "SET"
        statements.append(f"{table} ALTER COLUMN {column} {action} NOT NULL;")
    if new.default is not None and old.default != new.default:
        statements.append(f"{table} ALTER COLUMN {column} SET DEFAULT {new.default};")
    if new.unique and not old.unique:
        statements.append(f"{table} ADD UNIQUE ({column});")
    return tuple(statements), None


def _column_sql(change: Change, dialect: str, table: str):
    """Render a column change or report why it needs further planning.

    >>> from narabi.migrations.schema import Column
    >>> change = Change("drop_column", "items", before=Column("code", "text"))
    >>> _column_sql(change, "sqlite", 'ALTER TABLE "items"')
    ((), 'requires SQLite table rebuild planning')
    >>> _column_sql(change, "postgresql", 'ALTER TABLE "items"')
    (('ALTER TABLE "items" DROP COLUMN "code";',), None)
    """
    old, new = change.before, change.after
    match change.kind:
        case "rename_column":
            return (f"{table} RENAME COLUMN {identifier(old.name)} TO {identifier(new.name)};",), None
        case "add_column":
            if dialect == "sqlite" and (new.unique or new.primary):
                return (), "SQLite requires a table rebuild to add this column constraint"
            return (f"{table} ADD COLUMN {_field_sql(new._definition(), dialect)};",), None
        case "drop_column":
            if dialect == "sqlite":
                return (), "requires SQLite table rebuild planning"
            return (f"{table} DROP COLUMN {identifier(old.name)};",), None
        case "change_column":
            if dialect == "sqlite":
                return (), "requires SQLite table rebuild planning"
            return _postgres_column_changes(table, old, new)


def _sql(change: Change, dialect: str):
    old, new = change.before, change.after
    name = identifier(change.table)
    table = f"ALTER TABLE {name}"
    match change.kind:
        case "add_table":
            return (*_table_sql(new, dialect), *_lookup_statements(new.name, new.lookup or ())), None
        case "drop_table":
            return (f"DROP TABLE {name};",), None
        case "rename_column" | "add_column" | "drop_column" | "change_column":
            return _column_sql(change, dialect, table)
        case "drop_index" | "change_index":
            return (f"DROP INDEX {identifier(old.name)};",), None
        case "add_index":
            return (_index_sql(change.table, new, name=new.name),), None
        case "drop_check":
            return (), "requires finding or rebuilding the existing check constraint"
        case "add_check":
            if dialect == "sqlite":
                return (), "SQLite requires a table rebuild to add a check"
            return (f"{table} ADD CHECK ({new});",), None
    raise ValueError(f"Unsupported migration change {change.kind!r}")


def preview_sql(changes: Iterable[Change], dialect: str) -> SQLPreview:
    """Preview native statements and identify changes still requiring planning."""
    if dialect not in ("sqlite", "postgresql"):
        raise ValueError(f"Unsupported dialect: {dialect}")
    steps = ordered_changes(changes)
    statements, blocked, reviews = [], [], []
    for phase, group in groupby(steps, key=lambda change: _PHASES[change.kind]):
        changes_in_phase = list(group)
        if phase in (_PHASES["add_table"], _PHASES["drop_table"]):
            try:
                changes_in_phase = _order_tables(changes_in_phase, adding=phase == _PHASES["add_table"])
            except CycleError:
                blocked.extend((change, "cyclic table references require separate planning") for change in changes_in_phase)
                continue
        for change in changes_in_phase:
            sql, reason = _sql(change, dialect)
            statements.extend(sql)
            if reason is not None:
                blocked.append((change, reason))
            if change.kind == "add_column" and not change.after.nullable and change.after.default is None:
                reviews.append(f"Required column {change.table!r}.{change.after.name!r} may need a backfill.")
    return SQLPreview(
        tuple(statements), tuple(change for change in steps if destructive(change)),
        tuple(blocked), tuple(reviews),
    )
