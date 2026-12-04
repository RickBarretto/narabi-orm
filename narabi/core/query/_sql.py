"""Compile SELECT clauses and filters for immutable relations.

Compile relation metadata into SQL and bindings for the selected driver.
Keep SQL construction separate from execution so projections, filters, and
ordering share one interpretation of the relation.
"""

from collections.abc import Callable, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any

from ..database import identifier
from ..models.enums import bind_enum
from ..models.optimistic import VERSION
from ..models.timestamps import encode_datetime
from ..relations.references import reference_for
from .expressions import Aggregate, Field, Operand, compile_predicate

if TYPE_CHECKING:
    from ..database import Database
    from ..models.values import ValueColumns
    from ._associations import _Join
    from .relation import Relation


type _Bind = Callable[[object], str]
type _Comparison = tuple[str, str, object]


def _join_sql(relation: "Relation[Any]", index: int, join: "_Join") -> tuple[str, tuple[str, ...]]:
    """Render a direct or through join and return its stable ordering keys.

    Examples
    --------

        >>> from narabi import Primary, Ref, Relation, has_many, table
        >>> @table
        ... class Team:
        ...     id: Primary[int]
        ...
        ...     @has_many
        ...     def members(self) -> "Relation[Member]": ...
        >>> @table
        ... class Member:
        ...     id: Primary[int]
        ...     team: Ref[Team]

        >>> query = Team.all.join("members", kind="left")
        >>> clause, keys = _join_sql(query, 0, query._joins[0])
        >>> assert ' LEFT JOIN "member"' in clause
        >>> assert '"_narabi_root"."id" = "_narabi_join_0"."team_id"' in clause
        >>> keys
        ('"_narabi_join_0"."id"',)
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


def _ordering_sql(
    relation: "Relation[Any]", group_columns: tuple[str, ...], join_keys: Sequence[str],
    *, aggregate_rows: bool,
) -> str:
    """Append stable ordering without duplicating an explicit sort column.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")

        >>> _ordering_sql(Entry.all.order_by("id", descending=True), (), (), aggregate_rows=False)
        ' ORDER BY "id" DESC'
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


def _pagination_sql(relation: "Relation[Any]", database: "Database", bind: _Bind) -> str:
    """Bind limit and offset in statement order, including SQLite offset-only queries.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")

        >>> _pagination_sql(Entry.all[3:], db, lambda value: f"${value}")
        ' LIMIT -1 OFFSET $3'
    """
    sql = ""
    if relation.maximum is not None:
        sql += f" LIMIT {bind(relation.maximum)}"
    elif relation.offset:
        sql += database._driver.offset_without_limit
    if relation.offset:
        sql += f" OFFSET {bind(relation.offset)}"
    return sql


def _from_sql(relation: "Relation[Any]") -> tuple[str, list[str]]:
    """Render the table and joins along with the joins' default ordering keys.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        >>> _from_sql(Entry.all)
        (' FROM "entry"', [])
    """
    sql = f" FROM {relation.model._record_table}"
    if relation._joins:
        sql += ' AS "_narabi_root"'
    join_keys = []
    for index, join in enumerate(relation._joins):
        clause, keys = _join_sql(relation, index, join)
        sql += clause
        join_keys.extend(keys)
    return sql, join_keys


def select_sql(
    relation: "Relation[Any]", database: "Database", columns: str | None = None,
    *, aggregate_rows: bool = False, generic_plan: bool = False,
) -> tuple[str, list[object]]:
    """Compile a SELECT statement and its parameter list.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")

        >>> select_sql(Entry.where(label="Ada").limit(2), db)
        ('SELECT "id", "label" FROM "entry" WHERE "label" = ? ORDER BY "id" ASC LIMIT ?', ['Ada', 2])
    """
    if columns is None:
        columns = ", ".join(map(relation._field, relation.model._record_columns))
    source, join_keys = _from_sql(relation)
    sql = f"SELECT {columns}{source}"
    params = []

    def bind(value: object) -> str:
        """Collect parameters and number placeholders for a generic plan.

        Examples
        --------

            >>> from narabi import Database, Primary, table
            >>> @table
            ... class Entry:
            ...     id: Primary[int]
            ...     label: str
            >>> db = Database("sqlite", ":memory:")

            >>> sql, params = select_sql(Entry.where(label="Ada")[1:3], db, generic_plan=True)
            >>> assert 'WHERE "label" = $1' in sql
            >>> assert sql.endswith("LIMIT $2 OFFSET $3")
            >>> params
            ['Ada', 2, 1]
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


# The compiler binds its context and passes the comparison's path, operator, and value.
def _value_comparison(  # noqa: PLR0913, PLR0917
    relation: "Relation[Any]", database: "Database", bind: _Bind, path: str,
    operator: str, value: object,
) -> str | None:
    """Expand filters for persistent enums and fields stored in multiple columns.

    Examples
    --------

        >>> from narabi import Database, Primary, table, value
        >>> @value
        ... class Location:
        ...     aisle: str
        ...     shelf: int
        >>> @table
        ... class Item:
        ...     id: Primary[int]
        ...     location: Location
        >>> params = []
        >>> def bind(value):
        ...     params.append(value)
        ...     return "?"
        >>> db = Database("sqlite", ":memory:")
        >>> predicate = _value_comparison(Item.all, db, bind, "location", "=", Location("A", 3))
        >>> assert predicate == "(" + " AND ".join(f"{Item.all._field(path)} = ?" for path in ("location.aisle", "location.shelf")) + ")"
        >>> params
        ['A', 3]
    """
    model, name, _ = relation._field_owner(path)
    if name not in model._record_columns:
        name = next((logical for logical, physical in model._record_columns.items() if physical == name), name)
    enum = model._record_enum_fields.get(name)
    if enum is not None:
        return _enum_comparison(relation, bind, (model, name, enum), (path, operator, value))

    mapping = relation._value_columns(path)
    if mapping is None:
        return None
    return _mapped_comparison(relation, database, bind, mapping, (path, operator, value))


def _enum_comparison(
    relation: "Relation[Any]", bind: _Bind, enum_field: tuple[type, str, Any], comparison: _Comparison,
) -> str | None:
    """Render an enum lookup by name, or pass a null comparison through.

    Examples
    --------

        >>> _enum_comparison(None, None, (None, "status", None), ("status", "=", None)) is None
        True
    """
    model, name, enum = enum_field
    path, operator, value = comparison
    if operator not in ("=", "<>") or isinstance(value, Operand):
        raise ValueError("Enum filters require equality or inequality with a member or None")
    if value is None:
        return None
    parameter = bind(bind_enum(model, name, value, lookup_name=True))
    lookup = identifier(enum._record_enum.table)
    return f"{relation._field(path)} {operator} (SELECT id FROM {lookup} WHERE name = {parameter})"


def _mapped_comparison(
    relation: "Relation[Any]", database: "Database", bind: _Bind,
    mapping: "ValueColumns", comparison: _Comparison,
) -> str:
    """Compare all component columns of a value together.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> relation = SimpleNamespace(_field=str)
        >>> mapping = SimpleNamespace(name="point", paths=("point.x",))
        >>> _mapped_comparison(relation, None, None, mapping, ("point", "=", None))
        '(point.x IS NULL)'
    """
    path, operator, value = comparison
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


def where_sql(relation: "Relation[Any]", database: "Database", bind: _Bind) -> str:
    """Compile explicit filters, association membership, and soft-delete visibility.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")

        >>> where_sql(Entry.where(label=None), db, lambda _: "?")
        ' WHERE "label" IS NULL'
    """
    field_parameter = partial(relation._field_parameter, database)
    compare_value = partial(_value_comparison, relation, database, bind)
    predicates = []
    predicates.extend(
        _keyword_filter(relation._field, bind, field_parameter, compare_value, pair) for pair in relation.filters
    )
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


def _keyword_filter(
    field: Callable[[str], str], bind: _Bind, field_parameter: Callable[[str, object], object],
    compare_value: Callable[[str, str, object], str | None], pair: tuple[str, object],
) -> str:
    """Compile a keyword equality filter without binding SQL NULL.

    Examples
    --------

        >>> _keyword_filter(str, str, None, lambda *_: None, ("label", None))
        'label IS NULL'
    """
    name, value = pair
    expanded = compare_value(name, "=", value)
    if expanded is not None:
        return expanded
    if value is None:
        return f"{field(name)} IS NULL"
    return f"{field(name)} = {bind(field_parameter(name, value))}"


def field_owner(relation: "Relation[Any]", path: str) -> tuple[type[Any], str, str | None]:
    """Resolve a root or joined column path to model metadata.

    Examples
    --------

        >>> from narabi import Primary, Ref, Relation, has_many, table
        >>> @table
        ... class Team:
        ...     id: Primary[int]
        ...
        ...     @has_many
        ...     def members(self) -> "Relation[Member]": ...
        >>> @table
        ... class Member:
        ...     id: Primary[int]
        ...     team: Ref[Team]

        >>> field_owner(Team.all.join("members"), "members.team") == (Member, "team", "_narabi_join_0")
        True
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


def field_sql(relation: "Relation[Any]", path: str) -> str:
    """Render a logical or physical field as a quoted SQL column.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table(columns={"label": "display_name"})
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> field_sql(Entry.all, "label")
        '"display_name"'
    """
    model, name, alias = relation._field_owner(path)
    columns = model._record_columns
    if name in columns:
        name = columns[name]
    elif name not in columns.values():
        raise ValueError(f"Unknown field: {path}")
    column = identifier(name)
    return f"{identifier(alias)}.{column}" if alias else column


def operand_sql(relation: "Relation[Any]", operand: Operand, *, aggregates: bool) -> str:
    """Render a field or an aggregate expression in SQL.

    Examples
    --------

        >>> from narabi import Database, Primary, table
        >>> @table
        ... class Entry:
        ...     id: Primary[int]
        ...     label: str
        >>> db = Database("sqlite", ":memory:")

        >>> from narabi.query import count
        >>> operand_sql(Entry.all, count(), aggregates=True)
        'COUNT(*)'
    """
    if isinstance(operand, Field):
        return relation._field(operand._path)
    if isinstance(operand, Aggregate) and aggregates:
        if operand._function not in ("COUNT", "SUM", "AVG"):
            raise ValueError("Unknown aggregate function")
        column = relation._field(operand._field._path) if operand._field is not None else "*"
        return f"{operand._function}({column})"
    raise ValueError("Aggregate expressions require rows(), grouped ordering, or HAVING")


def field_value(relation: "Relation[Any]", name: str, value: object) -> object:
    """Resolve a reference filter to its scalar key.

    Examples
    --------

        >>> from narabi import Primary, Ref, Relation, has_many, table
        >>> @table
        ... class Team:
        ...     id: Primary[int]
        ...
        ...     @has_many
        ...     def members(self) -> "Relation[Member]": ...
        >>> @table
        ... class Member:
        ...     id: Primary[int]
        ...     team: Ref[Team]

        >>> field_value(Member.all, "team", Member(id=1, team=3).team)
        3
    """
    model, name, _ = relation._field_owner(name)
    reference = reference_for(model, name)
    if reference is None and name in model._record_columns.values():
        name = next(path for path, column in model._record_columns.items() if column == name)
        reference = model._record_references.get(name)
    return reference.key(value) if reference is not None else value


def field_parameter(relation: "Relation[Any]", database: "Database", name: str, value: object) -> object:
    """Encode a bound value using its field metadata.

    Examples
    --------

        >>> from narabi import Primary, Ref, Relation, has_many, table
        >>> @table
        ... class Team:
        ...     id: Primary[int]
        ...
        ...     @has_many
        ...     def members(self) -> "Relation[Member]": ...
        >>> @table
        ... class Member:
        ...     id: Primary[int]
        ...     team: Ref[Team]

        >>> from narabi import Database
        >>> db = Database("sqlite", ":memory:")
        >>> field_parameter(Member.all, db, "team", Member(id=1, team=3).team)
        3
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


def visible_join(relation: "Relation[Any]", model: type[Any], alias: str) -> str:
    """Exclude soft-deleted joined rows unless explicitly requested.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table(soft_delete=True)
        ... class Entry:
        ...     id: Primary[int]
        >>> visible_join(Entry.all, Entry, '"joined"')
        ' AND "joined"."deleted_at" IS NULL'
        >>> visible_join(Entry.all.with_deleted, Entry, '"joined"')
        ''
    """
    if getattr(model, "_record_soft_delete", False) and not relation._show_deleted:
        return f" AND {alias}.{identifier(model._record_columns['deleted_at'])} IS NULL"
    return ""
