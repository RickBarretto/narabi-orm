"""Render usable Narabi models from supported live catalog tables.

Read a live database as the source of truth during adoption. Generated
model names can follow inflection rules while explicit physical identifiers
keep the declarations tied to the tables and columns already present.

Warnings
--------
Inferred declarations can omit database-only details. Baseline migrations
separately after reviewing the live schema.
"""

import keyword
import re
from collections import Counter
from collections.abc import Iterable, Mapping

from ..models.inflection import singular_model_name
from .catalog import CatalogColumn, CatalogTable

_RESERVED_FIELDS = {
    "bool", "datetime", "float", "int", "str",
    "all", "avg", "bulk_insert", "bulk_upsert", "changed", "changes", "count", "create", "delete",
    "destroy", "discard_changes", "exists", "find", "find_by", "from_dict", "from_record",
    "order_by", "persisted", "refresh", "require", "restore", "save", "select", "sum",
    "to_dict", "to_json", "update", "validate", "where", "with_deleted",
}


def _available(name: str, used: set[str]) -> str:
    base = name
    number = 2
    while name in used or keyword.iskeyword(name):
        name = f"{base}_{number}"
        number += 1
    used.add(name)
    return name


def _field_name(name: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_").lower()
    if not base or base[0].isdigit():
        base = f"column_{base}"
    return _available(base, used)


def _unsupported(table: CatalogTable) -> str | None:
    if table.unsupported:
        return "unsupported table kind"
    if len(table.primary) != 1:
        return "requires a single-column primary key"
    reasons = (_unsupported_column(table, column) for column in table.columns)
    return next((reason for reason in reasons if reason is not None), None)


def _unsupported_column(table: CatalogTable, column: CatalogColumn) -> str | None:
    """Describe a column that prevents inferring a model.

    Examples
    --------

        >>> from .catalog import CatalogColumn
        >>> _unsupported_column(None, CatalogColumn("value", None, nullable=False))
        "unsupported type for column 'value'"
    """
    if column.kind is None:
        return f"unsupported type for column {column.name!r}"
    if column.name == table.primary[0] and column.nullable:
        return f"nullable primary key {column.name!r}"
    if column.generated or (column.automatic and (column.kind != "int" or table.primary != (column.name,))):
        return f"unsupported generated column {column.name!r}"
    return None


def _format_annotation(
    annotation: str, column: CatalogColumn, table: CatalogTable, imports: set[str], warnings: list[str],
) -> str:
    """Add model markers for a catalog column and warn about server defaults.

    Examples
    --------

        >>> from .catalog import CatalogColumn
        >>> column = CatalogColumn("id", "int", nullable=False, automatic=True)
        >>> table = CatalogTable("notes", (column,), ("id",), frozenset(), (), ())
        >>> imports = set()
        >>> _format_annotation("int", column, table, imports, [])
        'Primary[int] = Increment()'
        >>> imports
        {'Increment'}
    """
    annotation += " | None" if column.nullable else ""
    if column.name in table.unique and column.name not in table.primary:
        annotation = f"Unique[{annotation}]"
        imports.add("Unique")
    if column.name in table.primary:
        annotation = f"Primary[{annotation}]"
    if column.automatic:
        annotation += " = Increment()"
        imports.add("Increment")
    elif column.default:
        warnings.append(f"{table.name!r}.{column.name!r}: supply a value explicitly; server default stays in the database")
    return annotation


def _supported_tables(catalog: Iterable[CatalogTable]) -> tuple[dict[str, CatalogTable], list[str]]:
    """Sort supported tables by name and collect reasons for exclusions.

    Examples
    --------

        >>> table = CatalogTable("notes", (), (), frozenset(), (), ())
        >>> _supported_tables([table])
        ({}, ["Skipped 'notes': requires a single-column primary key"])
    """
    warnings = []
    tables: dict[str, CatalogTable] = {}
    for table in sorted(catalog, key=lambda item: item.name):
        if reason := _unsupported(table):
            warnings.append(f"Skipped {table.name!r}: {reason}")
        else:
            tables[table.name] = table
    return tables, warnings


# Reference rendering uses the catalog, inferred model names, and known primary types.
def _render_model(  # noqa: PLR0913, PLR0917
    table: CatalogTable, tables: Mapping[str, CatalogTable], class_names: Mapping[str, str],
    primary_kinds: Mapping[str, str | None], imports: set[str], warnings: list[str],
) -> tuple[str, bool]:
    """Render one inferred model and report whether it needs datetime.

    Examples
    --------

        >>> table = CatalogTable("notes", (), (), frozenset(), (), ())
        >>> _render_model(table, {}, {"notes": "Note"}, {}, set(), [])[0].splitlines()[-1]
        'class Note:'
    """
    name = table.name
    datetime_used = False
    columns = []
    overrides = {}
    field_names = set(_RESERVED_FIELDS)
    references = {source: (target, key) for source, target, key in table.references}
    reference_counts = Counter(source for source, _, _ in table.references)
    warnings.extend(f"{name!r}: {note}" for note in table.notes)
    for column in table.columns:
        field = _field_name(column.name, field_names)
        annotation = column.kind
        # Ruff S101 flags this invariant. _supported_tables has already
        # rejected catalog tables with an unknown column kind.
        assert annotation is not None
        physical = field
        if column.name in references:
            target, key = references[column.name]
            related = tables.get(target)
            if (related is not None and (key is None or related.primary == (key,))
                    and primary_kinds[target] == column.kind and reference_counts[column.name] == 1
                    and column.name not in table.primary):
                annotation = f"Ref[{class_names[target]}]"
                imports.add("Ref")
                physical += "_id"
            else:
                warnings.append(f"{name!r}.{column.name!r}: foreign key stays as a scalar field")
        datetime_used |= annotation == "datetime"
        annotation = _format_annotation(annotation, column, table, imports, warnings)
        if physical != column.name:
            overrides[field] = column.name
        columns.append(f"    {field}: {annotation}")
    mapping = f", columns={overrides!r}" if overrides else ""
    return "\n".join([f"@table(name={name!r}{mapping})", f"class {class_names[name]}:", *columns]), datetime_used


def render_models(
    catalog: Iterable[CatalogTable], *, inflections: Mapping[str, str] | None = None,
) -> tuple[str, list[str]]:
    """Return Python source and human-readable diagnostics."""
    tables, warnings = _supported_tables(catalog)
    if not tables:
        return "", warnings

    used = {"Increment", "Primary", "Ref", "Unique", "table", "datetime"}
    rules = inflections or {}
    class_names = {name: _available(singular_model_name(name, rules), used) for name in tables}
    primary_kinds = {
        name: next(column.kind for column in table.columns if column.name == table.primary[0])
        for name, table in tables.items()
    }
    imports = {"Primary", "table"}
    models = []
    datetime_used = False
    for table in tables.values():
        model, uses_datetime = _render_model(table, tables, class_names, primary_kinds, imports, warnings)
        models.append(model)
        datetime_used |= uses_datetime

    lines = ["from __future__ import annotations", ""]
    if datetime_used:
        lines.extend(("from datetime import datetime", ""))
    lines.append(f"from narabi import {', '.join(sorted(imports))}")
    return "\n".join(lines) + "\n\n\n" + "\n\n\n".join(models) + "\n", warnings
