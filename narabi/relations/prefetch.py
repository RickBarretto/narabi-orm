"""Fetch direct relationships in batches for a set of loaded records."""

from collections import defaultdict
from dataclasses import dataclass
from inspect import getattr_static
from itertools import batched

from .references import ReferenceField, cache_relationship, field_value
from ..query.relation import Relation
from .relationships import HasMany


@dataclass(frozen=True)
class Include:
    name: str
    descriptor: ReferenceField | HasMany
    target: type
    link: str

    async def load(self, records, database):
        reference = self.descriptor if isinstance(self.descriptor, ReferenceField) else None
        if reference is not None:
            keys = [reference.read(record) for record in records]
        else:
            keys = [record._record_state.key for record in records]

        groups = defaultdict(list)
        unique_keys = dict.fromkeys(key for key in keys if key is not None)
        # Stay under the parameter limit of older SQLite builds.
        for batch in batched(unique_keys, 500):
            for related in await Relation(self.target, database, membership=(self.link, batch)):
                groups[field_value(related, self.link)].append(related)

        for record, key in zip(records, keys):
            matches = groups.get(key, ())
            related = next(iter(matches), None) if reference is not None else tuple(matches)
            cache_relationship(record, self.descriptor, key, database, related)


def describe_include(model, name: str) -> Include:
    if not isinstance(name, str):
        raise TypeError("include() expects relationship names")
    descriptor = getattr_static(model, name, None)
    if isinstance(descriptor, ReferenceField):
        target = descriptor.target()
        return Include(name, descriptor, target, target._record_key)
    if isinstance(descriptor, HasMany):
        _, target = descriptor.signature(model)
        return Include(name, descriptor, target, descriptor._field(model, target))
    raise ValueError(f"Unknown relationship {model.__name__}.{name}")
