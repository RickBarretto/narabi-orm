"""Build and use associations attached to a relation.

Example scenario: relation_queries
"""

from typing import TYPE_CHECKING, Any

import attrs

from ..relations.references import cached_relationship, clear_relationship_cache

if TYPE_CHECKING:
    from ..relations.relationships import HasMany


@attrs.frozen
class _Association:
    """Identify an association and the parent row that owns it.

    Example scenario: relation_queries
    """

    parent: Any
    relationship: "HasMany"
    field: str
    key: object


@attrs.frozen
class _Through:
    """Identify the two references of a persistent link model.

    Example scenario: relation_queries
    """

    model: type
    source: str
    target: str


@attrs.frozen
class _Join:
    """Describe the fields and tables of an association join.

    Example scenario: relation_queries
    """

    name: str
    target: type
    source_field: str
    target_field: str
    kind: str
    through: _Through | None = None


_LINK = "@link"


def include_relations(relation, *names):
    """Preload the named relationships of the returned rows.

    Example scenario: relation_queries
    """
    from ..relations.prefetch import describe_include

    includes = {item.name: item for item in relation._includes}
    for name in names:
        if not isinstance(name, str) or name not in includes:
            item = describe_include(relation.model, name)
            includes[item.name] = item
    return attrs.evolve(relation, includes=tuple(includes.values()))


def prefetched_collection(relation):
    """Look up the unmodified association in the prefetch cache.

    Example scenario: relation_queries
    """
    association = relation._association
    if association is None or (
        relation._includes or any(join.name != _LINK for join in relation._joins)
        or relation._groups or relation._show_deleted
        or relation.expressions or relation.ordering is not None
        or relation.maximum is not None or relation.offset
        or relation.filters != ((association.field, association.key),)
    ):
        return None
    cached = cached_relationship(association.parent, association.relationship, association.key, relation.database)
    return cached.value if cached is not None else None


async def create_related(relation, values):
    """Create a row linked to the saved record that owns this relationship.

    Example scenario: relation_queries
    """
    association = relation._association
    if association is None:
        raise TypeError("Relation.create() requires a relationship")
    if association.field.startswith(f"{_LINK}."):
        raise TypeError("Create the link through its model")
    state = getattr(association.parent, "_record_state", None)
    if relation._unbound or state is None or state.key != association.key or state.database is not relation.database:
        raise ValueError("Relationship creation requires a saved parent")
    alias = attrs.fields_dict(relation.model)[association.field].alias
    if alias in values:
        raise ValueError(f"The relationship sets {alias}")
    result = await relation.model.create(db=relation.database, **{alias: association.key, **values})
    clear_relationship_cache(association.parent)
    return result


def join_relations(relation, *names, kind):
    """Join associations so their fields can be used in queries.

    Example scenario: relation_queries
    """
    from ..relations.relationships import describe_join

    if kind not in ("inner", "left"):
        raise ValueError("Join kind must be 'inner' or 'left'")
    joins = {join.name: join for join in relation._joins}
    for name in names:
        if not isinstance(name, str):
            raise TypeError("join() expects relationship names")
        if name in joins:
            if joins[name].kind != kind:
                raise ValueError(f"Conflicting join kinds for {name!r}")
            continue
        target, source_field, target_field, through = describe_join(relation.model, name)
        joins[name] = _Join(name, target, source_field, target_field, kind, through)
    return attrs.evolve(relation, joins=tuple(joins.values()))


async def through_records(relation, link, keys, database):
    """Load related records alongside their linking keys.

    Example scenario: relation_queries
    """
    field = f"{_LINK}.{link.source}"
    linked = attrs.evolve(relation._through(link), membership=(field, keys))
    paths = (field, *relation.model._record_columns)
    columns = ", ".join(map(linked._field, paths))
    sql, params = linked._select(database, columns)
    rows = await linked._fetch(database, sql, params, paths)
    return [(key, relation.model._record_from_row(row, database)) for key, *row in rows]
