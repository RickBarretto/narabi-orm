"""Fetch relationships in batches for a set of loaded records.

Load related rows for a collection before application code navigates its
relationships. A page of books can carry its already loaded authors,
avoiding a separate author query for each book.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from inspect import getattr_static
from itertools import batched
from typing import Any

from ..database import Database
from ..query.relation import Relation, _Through
from .references import ReferenceField, cache_relationship, field_value
from .relationships import HasMany


@dataclass(frozen=True)
class Include:
    name: str
    descriptor: ReferenceField | HasMany | Callable
    target: type
    link: str
    through: _Through | None = None
    source: str | None = None

    async def _load_groups(self, keys: Iterable[object], database: Database) -> dict[object, list[Any]]:
        """Group related records by the key of their source record.

        Examples
        --------

            >>> from asyncio import run
            >>> include = Include("members", None, object, "team")
            >>> assert not run(include._load_groups([], None))
        """
        groups = defaultdict(list)
        unique_keys = dict.fromkeys(key for key in keys if key is not None)
        # Stay under the parameter limit of older SQLite builds.
        for batch in batched(unique_keys, 500):
            if self.through is not None:
                for key, related in await Relation(self.target, database)._through_records(
                    self.through, batch, database,
                ):
                    groups[key].append(related)
            else:
                for related in await Relation(self.target, database, membership=(self.link, batch)):
                    groups[field_value(related, self.link)].append(related)
        return groups

    async def load(self, records: Sequence[Any], database: Database, *, strict: bool = False) -> None:
        if self.source is not None:
            keys = [field_value(record, self.source) for record in records]
        else:
            keys = [record._record_state.key for record in records]
        groups = await self._load_groups(keys, database)
        for record, key in zip(records, keys, strict=False):
            matches = groups.get(key, ())
            if strict:
                for match in matches:
                    match._record_strict_loading = True
            related = next(iter(matches), None) if self.source is not None else tuple(matches)
            cache_relationship(record, self.descriptor, key, database, related)


def describe_include(model: type[Any], name: str) -> Include:
    if not isinstance(name, str):
        raise TypeError("include() expects relationship names")
    descriptor = getattr_static(model, name, None)
    if isinstance(descriptor, ReferenceField):
        target = descriptor.target()
        return Include(name, descriptor, target, target._record_key, source=descriptor.name)
    if isinstance(descriptor, HasMany):
        _, target = descriptor.signature(model)
        through = descriptor._link(model, target)
        link = through.source if through is not None else descriptor._field(model, target)
        return Include(name, descriptor, target, link, through)
    if resolver := getattr(descriptor, "_record_join", None):
        target, source = resolver(model)
        return Include(name, descriptor, target, target._record_key, source=source)
    raise ValueError(f"Unknown relationship {model.__name__}.{name}")
