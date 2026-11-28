"""Link table models through relationship declarations."""

from functools import partial
from typing import get_args, get_origin, get_type_hints

from .database import database_for
from .references import cached_relationship, model_namespace, reference_for
from .relation import Relation, _Association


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
    for prefix in (singular, table):
        name = f"{prefix}_{model._record_key}"
        if name in related._record_fields:
            return name
    raise ValueError(f"Could not find a field linking {related.__name__} to {model.__name__}")


class HasMany:
    def __init__(self, function, via):
        self.function = function
        self.via = via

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

    async def __call__(self, instance, *, db=None):
        owner = type(instance)
        relation_type, target = self.signature(owner)
        if relation_type is not list:
            raise TypeError("Await this relationship property directly")
        value = getattr(instance, owner._record_key)
        if value is None:
            return []
        field = self._field(owner, target)
        database = database_for(getattr(instance, "_record_state", None), db)
        cached = cached_relationship(instance, self, value, database)
        if cached is not None:
            return list(cached.value)
        return await target.where(db=database, **{field: value})

    def __get__(self, instance, owner):
        if instance is None:
            return self
        relation_type, target = self.signature(owner)
        if relation_type is list:
            return partial(self, instance)
        field = self._field(owner, target)
        state = getattr(instance, "_record_state", None)
        key = state.key if state is not None else None
        database = state.database if state is not None else None
        relation = Relation(target, database, association=_Association(instance, self, field, key))
        return relation.where(**{field: key})


def has_many(method=None, *, via=None):
    """Declare a lazy relationship, optionally naming its link field."""

    def decorate(function):
        return HasMany(function, via)

    return decorate if method is None else decorate(method)
