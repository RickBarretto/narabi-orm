"""Read desired schema from the table models supplied by an application."""

from ..fields import Indexed, Unique
from ..models.optimistic import VERSION
from .schema import COLUMN_KINDS, Column, Index, Reference, Schema, Table


def schema_from_models(*models: type) -> Schema:
    """Describe the columns and indexes declared by a set of @table models."""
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
                for column, component in zip(physical, mapping.type._value_components.values()):
                    columns.append(Column(
                        column, COLUMN_KINDS[component.type], nullable=mapping.nullable,
                        unique=unique and len(physical) == 1,
                    ))
                if len(physical) > 1 and mapping.nullable:
                    checks.append(mapping.null_check(model._record_columns))
                if (Indexed,) in field.markers or (unique and len(physical) > 1):
                    indexes.append(Index(physical, unique=unique and len(physical) > 1))
                continue
            column = model._record_columns[name]
            reference = model._record_references.get(name)
            annotation = field.type
            link = None
            if reference is not None:
                target = reference.target()
                target_key = target._record_key
                annotation = target._record_metadata[target_key].type
                link = Reference(target._record_table_name, target._record_columns[target_key])
            kind = COLUMN_KINDS.get(annotation)
            if kind is None:
                raise TypeError(f"{model.__qualname__}.{name}: unsupported schema type {annotation!r}")
            nullable = field.nullable
            if name in model._record_managed_fields:
                nullable = name == "deleted_at"
            columns.append(Column(
                column, kind, primary=name == model._record_key,
                nullable=nullable, unique=(Unique,) in field.markers,
                auto_increment=name == model._record_automatic_key, references=link,
                default=1 if name == VERSION and model._record_optimistic_lock else None,
            ))
            if (Indexed,) in field.markers:
                indexes.append(Index((column,)))
        tables.append(Table(model._record_table_name, tuple(columns), tuple(indexes), tuple(checks)))
    schema = Schema(tuple(tables))
    schema.validate()
    return schema
