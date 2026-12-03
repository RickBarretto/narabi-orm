"""Compile and execute set-based relation updates.

Example scenario: relation_queries
"""

from ..models.optimistic import version_column
from ..models.timestamps import encode_datetime
from .expressions import Descending, Field, Predicate, _Arithmetic, compile_assignment


def validate_update(relation, values):
    """Require an explicit filter and reject modifiers that UPDATE cannot apply.

    Example scenario: relation_queries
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


def _assignments(relation, database, bind, name, value):
    """Compile one logical assignment, expanding component columns when present.

    Example scenario: relation_queries
    """
    from ..models.bulk import physical_values

    model = relation.model
    if name not in model._record_fields or name == model._record_key or name in model._record_managed_fields:
        raise ValueError(f"Invalid update field: {name!r}")
    if isinstance(value, (Field, _Arithmetic)):
        if name in model._record_enum_fields:
            raise ValueError("Enum assignments require an enum member")
        if name in model._record_value_fields:
            raise ValueError("Expression assignments require a scalar target field")
        column = relation._field(name)
        expression = compile_assignment(value, relation._field, bind)
        return [f"{column} = {expression}"]
    if isinstance(value, (Predicate, Descending)):
        raise TypeError("Expected a literal or an assignment expression")
    fields = physical_values(model, {name: relation._field_value(name, value)}, database)
    return [f"{relation._field(path)} = {bind(bound)}" for path, bound in fields.items()]


async def update_relation(relation, database, values, *, now):
    """Update matching records with one statement and preserve managed fields.

    Example scenario: relation_queries
    """
    params = []

    def bind(value):
        """Collect assignment and filter parameters in SQL order.

        Example scenario: relation_queries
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
