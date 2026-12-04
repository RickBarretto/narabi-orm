"""Read desired schema from the table models supplied by an application."""

from collections.abc import Iterable, Mapping
from enum import Enum
from typing import Any, cast

import attrs

from ..fields import Field, Indexed, Unique
from ..models.optimistic import VERSION
from ..models.values import ValueColumns
from .schema import COLUMN_KINDS, Column, Index, Reference, Schema, Table

type _MemberIDs = Mapping[type[Enum], Mapping[str, int]]


def _enum_lookups(
    models: Iterable[type], known: Mapping[str, Table],
) -> tuple[dict[str, Table], dict[type[Enum], dict[str, int]]]:
    """Build the lookup tables and member IDs used by enum fields.

    Examples
    --------

        >>> _enum_lookups((), {})
        ({}, {})
    """
    lookups = {}
    ids = {}
    for model in models:
        for enum in getattr(model, "_record_enum_fields", {}).values():
            if enum in ids:
                continue
            lookup = enum._record_enum
            if lookup.table in lookups:
                raise ValueError(f"Multiple enums use lookup table {lookup.table!r}")
            rows, retired = _lookup_rows(enum, known.get(lookup.table))
            ids[enum] = {name: number for number, name, _ in rows}
            lookups[lookup.table] = Table(
                lookup.table,
                (Column("id", "integer", primary=True),
                 Column("name", "text", unique=True), Column("value", lookup.kind, unique=True)),
                lookup=rows, retired=retired,
            )
    return lookups, ids


def _lookup_rows(enum: Any, previous: Table | None) -> tuple[tuple[tuple[int, str, int | str], ...], tuple[int, ...]]:
    """Preserve IDs and retired members from migration history.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> enum = SimpleNamespace(_record_enum=SimpleNamespace(members=(("READY", "ready"),)))
        >>> _lookup_rows(enum, None)
        (((0, 'READY', 'ready'),), ())
    """
    members = enum._record_enum.members
    if previous is None:
        return tuple((number, name, value) for number, (name, value) in enumerate(members)), ()
    if previous.lookup is None or {row[1:] for row in previous.lookup} != set(members):
        raise ValueError(
            f"{enum.__name__}: declaration differs from migration history. "
            "Write an explicit table.enum_values() migration."
        )
    return previous.lookup, previous.retired


def _scalar_column(model: Any, name: str, enum: Any, ids: _MemberIDs, known: Mapping[str, Table]) -> Column:
    """Read the storage type, constraints, and default of a scalar field.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Note:
        ...     id: Primary[int]
        >>> column = _scalar_column(Note, "id", None, {}, {})
        >>> column.kind, column.primary
        ('integer', True)
    """
    field = model._record_metadata[name]
    column = model._record_columns[name]
    reference = model._record_references.get(name)
    annotation = field.type
    link = None
    if reference is not None:
        target = reference.target()
        target_key = target._record_key
        annotation = target._record_metadata[target_key].type
        link = Reference(target._record_table_name, target._record_columns[target_key])
    default = None
    if enum is not None:
        link = Reference(enum._record_enum.table, "id", "restrict")
        annotation = int
        default = _enum_default(model, name, enum, ids, link, known)
    kind = COLUMN_KINDS.get(annotation)
    if kind is None:
        raise TypeError(f"{model.__qualname__}.{name}: unsupported schema type {annotation!r}")
    nullable = name == "deleted_at" if name in model._record_managed_fields else field.nullable
    return Column(
        column, kind, primary=name == model._record_key,
        nullable=nullable, unique=(Unique,) in field.markers,
        auto_increment=name == model._record_automatic_key, references=link,
        default=1 if name == VERSION and model._record_optimistic_lock else default,
    )


# Default assignment and validation need the existing schema and enum ID map.
def _enum_default(  # noqa: PLR0913, PLR0917
    model: Any, name: str, enum: type[Enum], ids: _MemberIDs,
    link: Reference, known: Mapping[str, Table],
) -> int | None:
    """Read a scalar enum default and reject implicit conversions of existing fields.

    Examples
    --------

        >>> from enum import Enum
        >>> from narabi import Primary, table
        >>> class Status(Enum):
        ...     READY = "ready"
        >>> @table
        ... class Note:
        ...     id: Primary[int]
        ...     status: str = "ready"
        >>> _enum_default(Note, "status", Status, {}, None, {}) is None
        True
    """
    declared = attrs.fields_dict(model)[name].default
    default = ids[enum][cast(Enum, declared).name] if type(declared) is enum else None
    prior = known.get(model._record_table_name)
    if prior is not None:
        column = model._record_columns[name]
        old_field = next((item for item in prior.columns if item.name == column), None)
        if old_field is not None and old_field.references != link:
            raise ValueError(f"{model.__name__}.{name}: explicitly migrate existing values to {link.table}")
    return default


def _model_tables(models: Iterable[type], ids: _MemberIDs, known: Mapping[str, Table]) -> list[Table]:
    """Build model tables with their column definitions, indexes, and checks.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table(name="notes")
        ... class Note:
        ...     id: Primary[int]
        >>> tables = _model_tables((Note,), {}, {})
        >>> tables[0].name, tables[0].columns[0].name
        ('notes', 'id')
    """
    tables = []
    for model in models:
        if not isinstance(model, type) or "_record_key" not in vars(model):
            raise TypeError("schema_from_models() expects @table models")
        tables.append(_model_table(model, ids, known))
    return tables


def _model_table(model: Any, ids: _MemberIDs, known: Mapping[str, Table]) -> Table:
    """Render a single table including its indexes and checks.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table(name="notes")
        ... class Note:
        ...     id: Primary[int]
        >>> _model_table(Note, {}, {}).name
        'notes'
    """
    columns = []
    indexes = []
    checks = []
    for name in model._record_fields:
        field = model._record_metadata[name]
        mapping = model._record_value_fields.get(name)
        if mapping is not None:
            mapped_columns, mapped_indexes, mapped_checks = _mapped_field(model._record_columns, mapping, field)
            columns.extend(mapped_columns)
            indexes.extend(mapped_indexes)
            checks.extend(mapped_checks)
            continue
        enum = model._record_enum_fields.get(name)
        column = _scalar_column(model, name, enum, ids, known)
        columns.append(column)
        if enum is not None or (Indexed,) in field.markers:
            indexes.append(Index((column.name,)))
    return Table(model._record_table_name, tuple(columns), tuple(indexes), tuple(checks))


def _mapped_field(
    names: Mapping[str, str], mapping: ValueColumns, field: Field,
) -> tuple[list[Column], list[Index], list[str]]:
    """Render a composite value as physical columns and constraints.

    Examples
    --------

        >>> from narabi import Primary, table, value
        >>> @value
        ... class Tag:
        ...     label: str
        >>> @table
        ... class Note:
        ...     id: Primary[int]
        ...     tag: Tag
        >>> mapping = Note._record_value_fields["tag"]
        >>> _mapped_field(Note._record_columns, mapping, Note._record_metadata["tag"])[0][0].kind
        'text'
    """
    columns, indexes, checks = [], [], []
    physical = tuple(names[path] for path in mapping.paths)
    unique = (Unique,) in field.markers
    for column, component in zip(physical, mapping.type._value_components.values(), strict=False):
        columns.append(Column(
            column, COLUMN_KINDS[component.type], nullable=mapping.nullable,
            unique=unique and len(physical) == 1,
        ))
    if len(physical) > 1 and mapping.nullable:
        checks.append(mapping.null_check(names))
    if (Indexed,) in field.markers or (unique and len(physical) > 1):
        indexes.append(Index(physical, unique=unique and len(physical) > 1))
    return columns, indexes, checks


def schema_from_models(*models: type, previous: Schema | None = None) -> Schema:
    """Describe the columns and indexes declared by a set of @table models."""
    known = {table.name: table for table in (previous.tables if previous else ())}
    lookups, ids = _enum_lookups(models, known)
    tables = _model_tables(models, ids, known)
    schema = Schema((*lookups.values(), *tables))
    schema.validate()
    return schema
