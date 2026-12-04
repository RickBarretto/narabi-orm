"""Compare two schema snapshots without opening a database connection."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace

from .schema import Column, Index, Schema, Table

SchemaValue = Table | Column | Index | str


@dataclass(frozen=True, slots=True)
class Change:
    kind: str
    table: str
    before: SchemaValue | None = None
    after: SchemaValue | None = None


def _indexes(table: Table) -> dict[str, Index]:
    result = {}
    for number, index in enumerate(table.indexes, 1):
        name = index.name or f"{table.name}_idx_{number}"
        result[name] = replace(index, name=name)
    return result


def _compare(kind: str, table: str, before: Mapping[str, SchemaValue], after: Mapping[str, SchemaValue]) -> Iterator[Change]:
    for key in sorted(before.keys() - after.keys()):
        yield Change(f"drop_{kind}", table, before=before[key])
    for key in sorted(after.keys() - before.keys()):
        yield Change(f"add_{kind}", table, after=after[key])
    for key in sorted(before.keys() & after.keys()):
        if before[key] != after[key]:
            yield Change(f"change_{kind}", table, before[key], after[key])


def _validate_renames(before: Mapping[str, Table], after: Mapping[str, Table], renames: Mapping[tuple[str, str], str]) -> None:
    """Require each rename to identify an old column and a distinct new column.

    Examples
    --------

        >>> before = {"items": Table("items", (Column("code", "text"),))}
        >>> after = {"items": Table("items", (Column("sku", "text"),))}
        >>> _validate_renames(before, after, {("items", "code"): "sku"})
        >>> _validate_renames(before, after, {("items", "missing"): "sku"})
        Traceback (most recent call last):
        ...
        ValueError: Invalid column rename items.missing to sku
    """
    rename_targets = set()
    for (table, old), new in renames.items():
        if table not in before or table not in after:
            raise ValueError(f"Cannot rename a column on {table!r}, which must exist in both schemas")
        old_names = {column.name for column in before[table].columns}
        new_names = {column.name for column in after[table].columns}
        if old not in old_names - new_names or new not in new_names - old_names:
            raise ValueError(f"Invalid column rename {table}.{old} to {new}")
        if (table, new) in rename_targets:
            raise ValueError(f"Duplicate column rename destination {table}.{new}")
        rename_targets.add((table, new))


def _column_changes(before: Table, after: Table, renames: Mapping[tuple[str, str], str], allow_drop_add: bool) -> Iterator[Change]:
    """Compare columns after applying explicit renames to the old names.

    Examples
    --------

        >>> before = Table("items", (Column("code", "text"),))
        >>> after = Table("items", (Column("sku", "text"),))
        >>> [change.kind for change in _column_changes(before, after, {("items", "code"): "sku"}, False)]
        ['rename_column']
    """
    name = before.name
    old_columns = {}
    for column in before.columns:
        new_name = renames.get((name, column.name), column.name)
        link = column.references
        if link is not None:
            link = replace(link, field=renames.get((link.table, link.field), link.field))
        normalized = replace(column, name=new_name, references=link)
        old_columns[new_name] = normalized
        if new_name != column.name:
            yield Change("rename_column", name, column, normalized)
    new_columns = {column.name: column for column in after.columns}
    if old_columns.keys() - new_columns.keys() and new_columns.keys() - old_columns.keys() and not allow_drop_add:
        raise ValueError(f"{name}: confirm column renames or pass allow_drop_add=True for intentional drops")
    yield from _compare("column", name, old_columns, new_columns)


def diff(
    previous: Schema,
    desired: Schema,
    *,
    renames: Mapping[tuple[str, str], str] | None = None,
    allow_drop_add: bool = False,
) -> tuple[Change, ...]:
    """Describe changes from previous to desired, with explicit column renames."""
    previous.validate()
    desired.validate()
    renames = dict(renames or {})
    before = {table.name: table for table in previous.tables}
    after = {table.name: table for table in desired.tables}
    common = before.keys() & after.keys()
    _validate_renames(before, after, renames)

    removed_tables = before.keys() - after.keys()
    added_tables = after.keys() - before.keys()
    if removed_tables and added_tables and not allow_drop_add:
        raise ValueError("Tables were removed and added. Confirm intentional drops with allow_drop_add=True")
    changes = [Change("drop_table", name, before=before[name]) for name in sorted(removed_tables)]
    changes.extend(Change("add_table", name, after=after[name]) for name in sorted(added_tables))

    for name in sorted(common):
        changes.extend(_column_changes(before[name], after[name], renames, allow_drop_add))

        old_indexes = {
            key: replace(index, fields=tuple(renames.get((name, field), field) for field in index.fields))
            for key, index in _indexes(before[name]).items()
        }
        changes.extend(_compare("index", name, old_indexes, _indexes(after[name])))
        changes.extend(_compare(
            "check", name, {check.strip(): check.strip() for check in before[name].checks},
            {check.strip(): check.strip() for check in after[name].checks},
        ))
    return tuple(changes)
