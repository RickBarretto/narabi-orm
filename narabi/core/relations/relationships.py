"""Link table models through relationship declarations."""

from functools import partial, wraps
from typing import get_args, get_origin, get_type_hints

from ..database import database_for
from ..query.relation import _LINK, Relation, _Association, _Through
from .references import (
    cached_relationship,
    field_value,
    model_namespace,
    reference_for,
    require_lazy_loading,
)


def relationship_field(model, related):
    table = model._record_table_name
    if table.endswith("ies"):
        singular = table[:-3] + "y"
    elif table.endswith(("sses", "shes", "ches", "xes", "zes")):
        singular = table[:-2]
    elif table.endswith("s") and not table.endswith("ss"):
        singular = table[:-1]
    else:
        singular = table
    candidates = (f"{prefix}_{model._record_key}" for prefix in (singular, table))
    if name := next((name for name in candidates if name in related._record_fields), None):
        return name
    raise ValueError(f"Could not find a field linking {related.__name__} to {model.__name__}")


class HasMany:
    def __init__(self, function, via, through):
        self.function = function
        self.via = via
        self.through = through

    @property
    def name(self):
        return self.function.__name__

    def signature(self, owner):
        try:
            hint = get_type_hints(self.function, localns=model_namespace(owner)).get("return")
        except NameError as error:
            raise TypeError(f"Unresolved relationship {owner.__qualname__}.{self.function.__name__}") from error
        origin = get_origin(hint)
        targets = get_args(hint)
        if origin not in (Relation, list) or len(targets) != 1 or not hasattr(targets[0], "_record_key"):
            raise TypeError("A has_many declaration must return Relation[Model] or list[Model]")
        return origin, targets[0]

    def _field(self, owner, target):
        if self.via is not None:
            reference = reference_for(target, self.via)
            if reference is not None and reference.target() is owner:
                return reference.name
            if reference is None and self.via in target._record_fields:
                return self.via
            raise ValueError(f"Invalid via={self.via!r} for {owner.__name__}.{self.function.__name__}")
        links = [
            name for name, reference in target._record_references.items()
            if reference.target() is owner
        ]
        if len(links) > 1:
            raise ValueError(f"Specify via for {owner.__name__}.{self.function.__name__}")
        return links[0] if links else relationship_field(owner, target)

    def _link(self, owner, target):
        link = self.through
        if link is None:
            return None
        for name, expected in ((link.source, owner), (link.target, target)):
            reference = link.model._record_references.get(name)
            if reference is None or reference.target() is not expected:
                raise ValueError(
                    f"{link.model.__qualname__}.{name} must be a Ref to {expected.__qualname__}"
                )
        return link

    async def __call__(self, instance, *, db=None):
        owner = type(instance)
        relation_type, target = self.signature(owner)
        if relation_type is not list:
            raise TypeError("Await this relationship property directly")
        state = getattr(instance, "_record_state", None)
        link = self._link(owner, target)
        value = getattr(state, "key", None) if link is not None else getattr(instance, owner._record_key)
        if value is None:
            return []
        database = database_for(state, db)
        cached = cached_relationship(instance, self, value, database)
        if cached is not None:
            return list(cached.value)
        require_lazy_loading(instance, self.name)
        if link is not None:
            return await Relation(target, database)._through(link).where(**{f"{_LINK}.{link.source}": value})
        field = self._field(owner, target)
        return await target.where(db=database, **{field: value})

    def __get__(self, instance, owner):
        if instance is None:
            return self
        relation_type, target = self.signature(owner)
        if relation_type is list:
            return partial(self, instance)
        link = self._link(owner, target)
        field = f"{_LINK}.{link.source}" if link is not None else self._field(owner, target)
        state = getattr(instance, "_record_state", None)
        key = state.key if state is not None else None
        database = state.database if state is not None else None
        relation = Relation(target, database, association=_Association(instance, self, field, key))
        if link is not None:
            relation = relation._through(link)
        return relation.where(**{field: key})


def _through_link(through, via, source, target):
    """Validate the link model before building a through collection.

    Examples
    --------

        >>> _through_link(object, None, "left", "right")
        Traceback (most recent call last):
        ...
        TypeError: through must be a persistent model
    """
    if not isinstance(through, type) or "_record_key" not in vars(through):
        raise TypeError("through must be a persistent model")
    if via is not None or not all(isinstance(name, str) and name for name in (source, target)):
        raise TypeError("through requires source and target reference names")
    if source == target:
        raise ValueError("source and target must name distinct references")
    return _Through(through, source, target)


def has_many(method=None, *, via=None, through=None, source=None, target=None):
    """Declare a collection, optionally through a persistent link model."""
    if through is None and (source is not None or target is not None):
        raise TypeError("source and target require through")
    link = _through_link(through, via, source, target) if through is not None else None

    def decorate(function):
        return HasMany(function, via, link)

    return decorate if method is None else decorate(method)


def _belongs_to_target(method, owner):
    """Read the model class from a single-record relationship annotation.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Team:
        ...     id: Primary[int]
        >>> def team(member) -> Team: ...
        >>> _belongs_to_target(team, Team) is Team
        True
    """
    hint = get_type_hints(method, localns=model_namespace(owner))["return"]
    targets = [target for target in get_args(hint) if target is not type(None)]
    target = targets[0] if len(targets) == 1 else hint
    if not hasattr(target, "_record_key"):
        raise TypeError("A belongs_to method must return a record type")
    return target


async def _fetch_parent(instance, db, relationship, name, edge):
    """Read an optional parent through a cached or database result.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> assert run(_fetch_parent(SimpleNamespace(team=None), None, None, "team", (None, "team"))) is None
    """
    target, field = edge
    value = field_value(instance, field)
    if value is None:
        return None
    database = database_for(getattr(instance, "_record_state", None), db)
    cached = cached_relationship(instance, relationship, value, database)
    if cached is not None:
        return cached.value
    require_lazy_loading(instance, name)
    return await target.find(value, db=database)


def belongs_to(method=None, *, via=None):
    """Fill in an empty method annotated with its related record."""

    def decorate(method):
        def resolve(owner):
            target = _belongs_to_target(method, owner)
            return target, via or relationship_field(target, owner)

        @wraps(method)
        async def fetch(self, *, db=None):
            return await _fetch_parent(self, db, fetch, method.__name__, resolve(type(self)))

        fetch._record_relationship = True
        fetch._record_join = resolve
        return fetch

    return decorate if method is None else decorate(method)


def describe_join(model, name):
    """Resolve the target and fields used to join an association."""
    from inspect import getattr_static

    descriptor = getattr_static(model, name, None)
    reference = reference_for(model, name)
    if reference is not None and descriptor is reference:
        target = reference.target()
        return target, reference.name, target._record_key, None
    if isinstance(descriptor, HasMany):
        _, target = descriptor.signature(model)
        link = descriptor._link(model, target)
        field = target._record_key if link is not None else descriptor._field(model, target)
        return target, model._record_key, field, link
    if resolver := getattr(descriptor, "_record_join", None):
        target, field = resolver(model)
        return target, field, target._record_key, None
    raise ValueError(f"Unknown relationship {model.__name__}.{name}")
