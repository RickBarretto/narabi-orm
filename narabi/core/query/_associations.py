"""Build and use associations attached to a relation."""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

import attrs

from ..relations.references import cached_relationship, clear_relationship_cache

if TYPE_CHECKING:
    from ..database import Database
    from ..relations.relationships import HasMany
    from .relation import Relation


@attrs.frozen
class _Association:
    """Identify an association and the parent row that owns it.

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

        >>> owner = Team(id=5)
        >>> association = _Association(owner, Team.members, "team", 5)
        >>> association.parent is owner and association.key == 5
        True
    """

    parent: Any
    relationship: "HasMany"
    field: str
    key: object


@attrs.frozen
class _Through:
    """Identify the two references of a persistent link model.

    Examples
    --------

        >>> link = _Through(dict, "author", "category")
        >>> link.model is dict and (link.source, link.target) == ("author", "category")
        True
    """

    model: type[Any]
    source: str
    target: str


@attrs.frozen
class _Join:
    """Describe the fields and tables of an association join.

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

        >>> join = _Join("members", Member, "id", "team", "left")
        >>> join.target is Member and join.through is None
        True
    """

    name: str
    target: type[Any]
    source_field: str
    target_field: str
    kind: str
    through: _Through | None = None


_LINK = "@link"


def include_relations[R: Relation[Any]](relation: R, *names: str) -> R:
    """Preload the named relationships of the returned rows.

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

        >>> query = include_relations(Team.all, "members", "members")
        >>> [include.name for include in query._includes]
        ['members']
    """
    from ..relations.prefetch import describe_include

    includes = {item.name: item for item in relation._includes}
    for name in names:
        if not isinstance(name, str) or name not in includes:
            item = describe_include(relation.model, name)
            includes[item.name] = item
    return attrs.evolve(relation, includes=tuple(includes.values()))


def prefetched_collection[T](relation: "Relation[T]") -> tuple[T, ...] | None:
    """Look up the unmodified association in the prefetch cache.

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

        >>> from narabi.relations.references import cache_relationship
        >>> owner = Team(id=5)
        >>> relationship = Team.members
        >>> association = _Association(owner, relationship, "team", 5)
        >>> from narabi import Database
        >>> db = Database("sqlite", ":memory:")
        >>> query = Relation(Member, db, filters=(("team", 5),), association=association)
        >>> member = Member(id=7, team=5)
        >>> cache_relationship(owner, relationship, 5, db, (member,))
        >>> prefetched_collection(query) == (member,)
        True
        >>> prefetched_collection(query.limit(1)) is None
        True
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


async def create_related[T](relation: "Relation[T]", values: Mapping[str, object]) -> T:
    """Create a row linked to the saved record that owns this relationship.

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

        >>> import asyncio
        >>> from narabi import Database
        >>> async def add_member():
        ...     db = Database("sqlite", ":memory:")
        ...     async with db.transaction():
        ...         _ = await db.execute("CREATE TABLE team (id INTEGER PRIMARY KEY)")
        ...         _ = await db.execute("CREATE TABLE member (id INTEGER PRIMARY KEY, team_id INTEGER)")
        ...         team = await Team.create(db=db, id=1)
        ...         member = await create_related(team.members, {"id": 2})
        ...         return member.team.id
        >>> asyncio.run(add_member())
        1
    """
    association = relation._association
    if association is None:
        raise TypeError("Relation.create() requires a relationship")
    if association.field.startswith(f"{_LINK}."):
        raise TypeError("Create the link through its model")
    state = getattr(association.parent, "_record_state", None)
    if relation._unbound or state is None or state.key != association.key or state.database is not relation.database:
        raise ValueError("Relationship creation requires a saved parent")
    model = cast(type[Any], relation.model)
    alias = cast(str, attrs.fields_dict(model)[association.field].alias)
    if alias in values:
        raise ValueError(f"The relationship sets {alias}")
    result = await model.create(db=relation.database, **{alias: association.key, **values})
    clear_relationship_cache(association.parent)
    return result


def join_relations[R: Relation[Any]](relation: R, *names: str, kind: str) -> R:
    """Join associations so their fields can be used in queries.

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

        >>> query = join_relations(Team.all, "members", kind="left")
        >>> join_relations(query, "members", kind="left")._joins == query._joins
        True
        >>> query._joins[0].target is Member
        True
    """
    if kind not in ("inner", "left"):
        raise ValueError("Join kind must be 'inner' or 'left'")
    joins = {join.name: join for join in relation._joins}
    for name in names:
        _add_join(joins, relation.model, name, kind)
    return attrs.evolve(relation, joins=tuple(joins.values()))


def _add_join(joins: dict[str, _Join], model: type, name: str, kind: str) -> None:
    """Add a named join, preserving the order of previously requested joins.

    Examples
    --------

        >>> _add_join({}, None, 1, "inner")
        Traceback (most recent call last):
        ...
        TypeError: join() expects relationship names
    """
    from ..relations.relationships import describe_join

    if not isinstance(name, str):
        raise TypeError("join() expects relationship names")
    existing = joins.get(name)
    if existing is not None:
        if existing.kind != kind:
            raise ValueError(f"Conflicting join kinds for {name!r}")
        return
    target, source_field, target_field, through = describe_join(model, name)
    joins[name] = _Join(name, target, source_field, target_field, kind, through)


async def through_records[T](
    relation: "Relation[T]", link: _Through, keys: tuple[object, ...], database: "Database",
) -> list[tuple[object, T]]:
    """Load related records alongside their linking keys.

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

        >>> import asyncio
        >>> from narabi import Database
        >>> from unittest.mock import AsyncMock, patch
        >>> db = Database("sqlite", ":memory:")
        >>> link = _Through(Member, "id", "team")
        >>> with patch.object(db, "execute", AsyncMock(return_value=[(7, 3)])) as execute:
        ...     linked = asyncio.run(through_records(Team.where(db=db), link, (7,), db))
        ...     assert execute.await_args.args[1] == [7]
        >>> [(key, team.id) for key, team in linked]
        [(7, 3)]
    """
    field = f"{_LINK}.{link.source}"
    linked = attrs.evolve(relation._through(link), membership=(field, keys))
    model = cast(type[Any], relation.model)
    paths = (field, *model._record_columns)
    columns = ", ".join(map(linked._field, paths))
    sql, params = linked._select(database, columns)
    rows = await linked._fetch(database, sql, params, paths)
    return [(key, model._record_from_row(row, database)) for key, *row in rows]
