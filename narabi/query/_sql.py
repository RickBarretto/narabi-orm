"""Compile SELECT clauses and filters for immutable relations.

Example scenario: relation_queries
"""

from functools import partial

from ..database import identifier
from ..models.enums import bind_enum
from ..models.optimistic import VERSION
from ..models.timestamps import encode_datetime
from ..relations.references import reference_for
from .expressions import Aggregate, Field, Operand, compile_predicate


def _join_sql(relation, index, join):
    """Render a direct or through join and return its stable ordering keys.

    Example scenario: relation_queries
    """
    alias = identifier(f"_narabi_join_{index}")
    source = relation._field(join.source_field)
    target = relation._field(f"{join.name}.{join.target_field}")
    table = f"{join.target._record_table} AS {alias}"
    visible = relation._visible_join(join.target, alias)
    link_keys = ()
    if join.through is None:
        condition = f"{source} = {target}{visible}"
    else:
        link = join.through
        link_alias = identifier(f"_narabi_link_{index}")
        link_source = identifier(link.model._record_columns[link.source])
        link_target = identifier(link.model._record_columns[link.target])
        link_table = f"{link.model._record_table} AS {link_alias}"
        link_visible = relation._visible_join(link.model, link_alias)
        table = f"({link_table} INNER JOIN {table} ON {link_alias}.{link_target} = {target}{visible})"
        condition = f"{source} = {link_alias}.{link_source}{link_visible}"
        link_key = identifier(link.model._record_columns[link.model._record_key])
        link_keys = (f"{link_alias}.{link_key}",)
    target_key = relation._field(f"{join.name}.{join.target._record_key}")
    return f" {join.kind.upper()} JOIN {table} ON {condition}", (*link_keys, target_key)


def _ordering_sql(relation, group_columns, join_keys, *, aggregate_rows):
    """Append stable ordering without duplicating an explicit sort column.

    Example scenario: relation_queries
    """
    ordering = []
    explicit = None
    if relation.ordering is not None:
        operand, descending = relation.ordering
        render = relation._group_operand if group_columns or aggregate_rows else relation._operand
        explicit = render(operand)
        ordering.append(f"{explicit} " + ("DESC" if descending else "ASC"))
    defaults = group_columns
    if not group_columns and not aggregate_rows:
        defaults = (relation._field(relation.model._record_key), *join_keys)
    ordering.extend(f"{name} ASC" for name in defaults if name != explicit)
    return " ORDER BY " + ", ".join(ordering) if ordering else ""


def _pagination_sql(relation, database, bind):
    """Bind limit and offset in statement order, including SQLite offset-only queries.

    Example scenario: relation_queries
    """
    sql = ""
    if relation.maximum is not None:
        sql += f" LIMIT {bind(relation.maximum)}"
    elif relation.offset and database.backend == "sqlite":
        sql += " LIMIT -1"
    if relation.offset:
        sql += f" OFFSET {bind(relation.offset)}"
    return sql


def select_sql(relation, database, columns=None, *, aggregate_rows=False, generic_plan=False):
    """Compile a SELECT statement and its parameter list.

    Example scenario: relation_queries
    """
    if columns is None:
        columns = ", ".join(map(relation._field, relation.model._record_columns))
    sql = f"SELECT {columns} FROM {relation.model._record_table}"
    if relation._joins:
        sql += ' AS "_narabi_root"'
    join_keys = []
    for index, join in enumerate(relation._joins):
        clause, keys = _join_sql(relation, index, join)
        sql += clause
        join_keys.extend(keys)
    params = []

    def bind(value):
        """Collect parameters and number placeholders for a generic plan.

        Example scenario: relation_queries
        """
        params.append(value)
        return f"${len(params)}" if generic_plan else database.placeholder

    sql += relation._where_sql(database, bind)
    group_columns = tuple(dict.fromkeys(map(relation._field, relation._groups)))
    if group_columns:
        sql += " GROUP BY " + ", ".join(group_columns)
    if relation._having:
        field_parameter = partial(relation._field_parameter, database)
        sql += " HAVING " + " AND ".join(
            compile_predicate(
                expression, relation._group_operand, bind, database.backend,
                field_parameter, relation._group_value_comparison,
            )
            for expression in relation._having
        )
    sql += _ordering_sql(relation, group_columns, join_keys, aggregate_rows=aggregate_rows)
    sql += _pagination_sql(relation, database, bind)
    return sql, params


def _value_comparison(relation, database, bind, path, operator, value):
    """Expand filters for persistent enums and fields stored in multiple columns.

    Example scenario: relation_queries
    """
    model, name, _ = relation._field_owner(path)
    if name not in model._record_columns:
        name = next((logical for logical, physical in model._record_columns.items() if physical == name), name)
    enum = model._record_enum_fields.get(name)
    if enum is not None:
        if operator not in ("=", "<>") or isinstance(value, Operand):
            raise ValueError("Enum filters require equality or inequality with a member or None")
        if value is None:
            return None
        parameter = bind(bind_enum(model, name, value, lookup_name=True))
        lookup = identifier(enum._record_enum.table)
        return f"{relation._field(path)} {operator} (SELECT id FROM {lookup} WHERE name = {parameter})"

    mapping = relation._value_columns(path)
    if mapping is None:
        return None
    if operator not in ("=", "<>") or isinstance(value, Operand):
        raise ValueError("Whole-value predicates require equality or inequality with a value or None")
    qualifier = path[:-len(mapping.name)]
    if value is None:
        parts = [f"{relation._field(qualifier + name)} IS NULL" for name in mapping.paths]
    else:
        parts = [
            f"{relation._field(qualifier + name)} = {bind(component)}"
            for name, component in mapping.unpack(value, database.backend).items()
        ]
    combined = "(" + " AND ".join(parts) + ")"
    return combined if operator == "=" else f"NOT {combined}"


def where_sql(relation, database, bind):
    """Compile explicit filters, association membership, and soft-delete visibility.

    Example scenario: relation_queries
    """
    field_parameter = partial(relation._field_parameter, database)
    compare_value = partial(_value_comparison, relation, database, bind)
    predicates = []
    for name, value in relation.filters:
        expanded = compare_value(name, "=", value)
        if expanded is not None:
            predicates.append(expanded)
        elif value is None:
            predicates.append(f"{relation._field(name)} IS NULL")
        else:
            predicates.append(f"{relation._field(name)} = {bind(field_parameter(name, value))}")
    predicates.extend(
        compile_predicate(expression, relation._operand, bind, database.backend, field_parameter, compare_value)
        for expression in relation.expressions
    )
    if relation._membership is not None:
        name, values = relation._membership
        placeholders = ", ".join(map(bind, values))
        predicates.append(f"{relation._field(name)} IN ({placeholders})")
    if getattr(relation.model, "_record_soft_delete", False) and not relation._show_deleted:
        predicates.append(f"{relation._field('deleted_at')} IS NULL")
    return " WHERE " + " AND ".join(predicates) if predicates else ""


def field_owner(relation, path):
    """Resolve a root or joined column path to model metadata.

    Example scenario: relation_queries
    """
    association, dot, name = path.partition(".")
    if (
        not dot or association in relation.model._record_value_fields
        or path in relation.model._record_columns.values()
    ):
        return relation.model, path, "_narabi_root" if relation._joins else None
    for index, join in enumerate(relation._joins):
        if join.name == association:
            return join.target, name, f"_narabi_join_{index}"
    raise ValueError(f"Unknown joined association: {association}")


def field_sql(relation, path):
    """Render a logical or physical field as a quoted SQL column.

    Example scenario: relation_queries
    """
    model, name, alias = relation._field_owner(path)
    columns = model._record_columns
    if name in columns:
        name = columns[name]
    elif name not in columns.values():
        raise ValueError(f"Unknown field: {path}")
    column = identifier(name)
    return f"{identifier(alias)}.{column}" if alias else column


def operand_sql(relation, operand, *, aggregates):
    """Render a field or an aggregate expression in SQL.

    Example scenario: relation_queries
    """
    if isinstance(operand, Field):
        return relation._field(operand._path)
    if isinstance(operand, Aggregate) and aggregates:
        if operand._function not in ("COUNT", "SUM", "AVG"):
            raise ValueError("Unknown aggregate function")
        column = relation._field(operand._field._path) if operand._field is not None else "*"
        return f"{operand._function}({column})"
    raise ValueError("Aggregate expressions require rows(), grouped ordering, or HAVING")


def field_value(relation, name, value):
    """Resolve a reference filter to its scalar key.

    Example scenario: relation_queries
    """
    model, name, _ = relation._field_owner(name)
    reference = reference_for(model, name)
    if reference is None and name in model._record_columns.values():
        name = next(path for path, column in model._record_columns.items() if column == name)
        reference = model._record_references.get(name)
    return reference.key(value) if reference is not None else value


def field_parameter(relation, database, name, value):
    """Encode a bound value using its field metadata.

    Example scenario: relation_queries
    """
    value = relation._field_value(name, value)
    model, field, _ = relation._field_owner(name)
    if field in model._record_columns.values() and field not in model._record_columns:
        field = next(path for path, column in model._record_columns.items() if column == field)
    parent, dot, component = field.partition(".")
    if dot and parent in model._record_value_fields:
        return model._record_value_fields[parent].unpack_component(component, value, database.backend)
    if field != VERSION and field in model._record_managed_fields:
        value = encode_datetime(value, database.backend)
    return bind_enum(model, field, value)


def visible_join(relation, model, alias):
    """Exclude soft-deleted joined rows unless explicitly requested.

    Example scenario: relation_queries
    """
    if getattr(model, "_record_soft_delete", False) and not relation._show_deleted:
        return f" AND {alias}.{identifier(model._record_columns['deleted_at'])} IS NULL"
    return ""
