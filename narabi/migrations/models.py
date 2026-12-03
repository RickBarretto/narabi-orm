"""Read desired schema from the table models supplied by an application."""

import attrs

from ..fields import Indexed, Unique
from ..models.optimistic import VERSION
from .schema import COLUMN_KINDS, Column, Index, Reference, Schema, Table


def _enum_lookups(models, known):
    """Build the lookup tables and member IDs used by enum fields.

    >>> _enum_lookups((), {})
    ({}, {})
    """
    lookups = {}
    ids = {}
    for model in models:
        for enum in getattr(model, "_record_enum_fields", {}).values():
            lookup = enum._record_enum
            if enum in ids:
                continue
            if lookup.table in lookups:
                raise ValueError(f"Multiple enums use lookup table {lookup.table!r}")
            old = known.get(lookup.table)
            rows = tuple((number, name, value) for number, (name, value) in enumerate(lookup.members))
            retired = ()
            if old is not None:
                if old.lookup is None or {row[1:] for row in old.lookup} != set(lookup.members):
                    raise ValueError(
                        f"{enum.__name__}: declaration differs from migration history. "
                        "Write an explicit table.enum_values() migration."
                    )
                rows, retired = old.lookup, old.retired
            ids[enum] = {name: number for number, name, _ in rows}
            lookups[lookup.table] = Table(
                lookup.table,
                (Column("id", "integer", primary=True),
                 Column("name", "text", unique=True), Column("value", lookup.kind, unique=True)),
                lookup=rows, retired=retired,
            )
    return lookups, ids


def _scalar_column(model, name, field, enum, ids, known):
    """Read the storage type, constraints, and default of a scalar field.

    >>> from narabi import Primary, table
    >>> @table
    ... class Note:
    ...     id: Primary[int]
    >>> column = _scalar_column(Note, "id", Note._record_metadata["id"], None, {}, {})
    >>> column.kind, column.primary
    ('integer', True)
    """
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
        declared = attrs.fields_dict(model)[name].default
        if type(declared) is enum:
            default = ids[enum][declared.name]
        if model._record_table_name in known:
            prior = known[model._record_table_name]
            old_field = next((item for item in prior.columns if item.name == column), None)
            if old_field is not None and old_field.references != link:
                raise ValueError(f"{model.__name__}.{name}: explicitly migrate existing values to {link.table}")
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


def _model_tables(models, ids, known):
    """Build model tables with their column definitions, indexes, and checks.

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
        columns = []
        indexes = []
        checks = []
        for name in model._record_fields:
            field = model._record_metadata[name]
            mapping = model._record_value_fields.get(name)
            if mapping is not None:
                physical = tuple(model._record_columns[path] for path in mapping.paths)
                unique = (Unique,) in field.markers
                for column, component in zip(physical, mapping.type._value_components.values(), strict=False):
                    columns.append(Column(
                        column, COLUMN_KINDS[component.type], nullable=mapping.nullable,
                        unique=unique and len(physical) == 1,
                    ))
                if len(physical) > 1 and mapping.nullable:
                    checks.append(mapping.null_check(model._record_columns))
                if (Indexed,) in field.markers or (unique and len(physical) > 1):
                    indexes.append(Index(physical, unique=unique and len(physical) > 1))
                continue
            enum = model._record_enum_fields.get(name)
            column = _scalar_column(model, name, field, enum, ids, known)
            columns.append(column)
            if enum is not None or (Indexed,) in field.markers:
                indexes.append(Index((column.name,)))
        tables.append(Table(model._record_table_name, tuple(columns), tuple(indexes), tuple(checks)))
    return tables


def schema_from_models(*models: type, previous: Schema | None = None) -> Schema:
    """Describe the columns and indexes declared by a set of @table models."""
    known = {table.name: table for table in (previous.tables if previous else ())}
    lookups, ids = _enum_lookups(models, known)
    tables = _model_tables(models, ids, known)
    schema = Schema((*lookups.values(), *tables))
    schema.validate()
    return schema
