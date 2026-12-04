"""Generate editable Python migrations from a structural diff."""

from collections.abc import Iterable, Iterator
from itertools import groupby
from typing import cast

from .diff import Change
from .schema import Column, Index, Table

_TYPES = {"integer": "int", "text": "str", "boolean": "bool", "real": "float", "datetime": "datetime"}
_PHASES = {
    "drop_check": 0,
    "drop_index": 0,
    "change_index": 0,
    "rename_column": 1,
    "add_table": 2,
    "drop_column": 3,
    "change_column": 3,
    "add_column": 3,
    "add_index": 4,
    "add_check": 4,
    "drop_table": 5,
}


def ordered_changes(changes: Iterable[Change]) -> list[Change]:
    changes = tuple(changes)
    for change in changes:
        if change.kind not in _PHASES:
            raise ValueError(f"Unsupported migration change {change.kind!r}")
    added_indexes = (
        Change("add_index", change.table, after=change.after)
        for change in changes if change.kind == "change_index"
    )
    return sorted((*changes, *added_indexes), key=lambda change: (
        _PHASES[change.kind], change.kind != "add_table" or cast(Table, change.after).lookup is None, change.table,
    ))


def destructive(change: Change) -> bool:
    if change.kind in ("drop_table", "drop_column"):
        return True
    if change.kind == "change_column":
        return cast(Column, change.before).kind != cast(Column, change.after).kind
    return False


def _annotation(column: Column, *, markers: bool) -> str:
    annotation = _TYPES[column.kind]
    if markers and column.unique:
        annotation = f"Unique[{annotation}]"
    if markers and column.primary:
        annotation = f"Primary[{annotation}]"
    return f"{annotation} | None" if column.nullable else annotation


def _reference(column: Column) -> tuple[str, str] | tuple[str, str, str] | None:
    link = column.references
    if link is None:
        return None
    return (link.table, link.field) if link.on_delete is None else (link.table, link.field, link.on_delete)


def _add_column(column: Column) -> str:
    args = [repr(column.name), _annotation(column, markers=True)]
    if column.auto_increment:
        args.append("auto_increment=True")
    if column.references is not None:
        args.append(f"references={_reference(column)!r}")
    if column.default is not None:
        args.append(f"default={column.default}")
    return f"table.add({', '.join(args)})"


def _change_column(before: Column, after: Column) -> str:
    args = [repr(after.name), _annotation(after, markers=False)]
    for name in ("primary", "unique", "auto_increment", "default"):
        if getattr(before, name) != getattr(after, name):
            args.append(f"{name}={getattr(after, name)!r}")
    if before.references != after.references:
        args.append(f"references={_reference(after)!r}")
    return f"table.change({', '.join(args)})"


def _add_index(index: Index) -> str:
    args = [repr(field) for field in index.fields]
    if index.name is not None:
        args.append(f"name={index.name!r}")
    if index.unique:
        args.append("unique=True")
    return f"table.index({', '.join(args)})"


def _create_table(table: Table) -> list[str]:
    return [
        *map(_add_column, table.columns),
        *map(_add_index, table.indexes),
        *(f"table.check({check!r})" for check in table.checks),
        *(["table.enum_values(" + repr({key: (name, value) for key, name, value in table.lookup}) + ")"]
          if table.lookup is not None else []),
    ]


def _operation(change: Change) -> str:
    old, new = cast(Column, change.before), cast(Column, change.after)
    match change.kind:
        case "drop_column":
            return f"table.remove({old.name!r})"
        case "add_column":
            return _add_column(new)
        case "rename_column":
            return f"table.rename({old.name!r}, to={new.name!r})"
        case "change_column":
            return _change_column(old, new)
    return _auxiliary_operation(change)


def _auxiliary_operation(change: Change) -> str:
    """Render an index or check operation in a migration.

    Examples
    --------

        >>> _auxiliary_operation(Change("add_check", "items", after="quantity >= 0"))
        "table.check('quantity >= 0')"
    """
    match change.kind:
        case "drop_index" | "change_index":
            return f"table.drop_index({cast(Index, change.before).name!r})"
        case "add_index":
            return _add_index(cast(Index, change.after))
        case "drop_check":
            return f"table.drop_check({change.before!r})"
        case "add_check":
            return f"table.check({change.after!r})"
    raise ValueError(f"Unsupported table edit {change.kind!r}")


def _table_operations(edits: Iterable[Change]) -> Iterator[str]:
    """Yield edits with a review comment before destructive operations.

    Examples
    --------

        >>> from .schema import Column
        >>> list(_table_operations([Change("drop_column", "items", before=Column("code", "text"))]))
        ['# Destructive: review data before applying this change.', "table.remove('code')"]
    """
    for change in edits:
        if destructive(change):
            yield "# Destructive: review data before applying this change."
        yield _operation(change)


def generate_migration(changes: Iterable[Change]) -> str:
    """Render Python source for a structural migration. The caller owns the file."""
    ordered = ordered_changes(changes)
    body = []
    for (_, name), group in groupby(ordered, key=lambda change: (_PHASES[change.kind], change.table)):
        edits = list(group)
        first = edits[0]
        if first.kind == "drop_table":
            body.extend(["    # Destructive: drops the table and its data.", f"    query.drop({name!r})"])
            continue
        if first.kind == "add_table":
            method, operations = "create", _create_table(cast(Table, first.after))
        else:
            method, operations = "table", _table_operations(edits)
        body.append(f"    async with query.{method}({name!r}) as table:")
        body.extend(f"        {operation}" for operation in operations)
    source = [
        "from datetime import datetime",
        "",
        "from narabi import Primary, Unique, migrate",
        "",
        "",
        "@migrate",
        "async def change_schema(query):",
        '    """Apply the reviewed structural changes."""',
        *(body or ["    pass"]),
    ]
    return "\n".join(source) + "\n"
