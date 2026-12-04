"""Reconstruct a schema from structural migration steps.

Reconstruct the schema described by migration history without connecting
to a database. The result gives diff generation a starting point and
retains structural details that have no model annotation.
"""

from collections.abc import Iterable, Iterator
from types import FunctionType, ModuleType

from .dsl import StructuralQuery
from .schema import Schema

type _Declaration = tuple[ModuleType, FunctionType, str]


def migration_steps(modules: Iterable[ModuleType]) -> Iterator[_Declaration]:
    for module in modules:
        if not isinstance(module, ModuleType):
            raise TypeError("replay() expects imported migration modules")
        seen: set[FunctionType] = set()
        functions = (
            item for item in tuple(vars(module).values())
            if isinstance(item, FunctionType) and item.__module__ == module.__name__ and item not in seen
        )
        for step in functions:
            kind = getattr(step, "_record_migration_kind", None)
            if kind is None:
                continue
            seen.add(step)
            yield module, step, kind


async def replay_steps(
    query: StructuralQuery, steps: Iterable[_Declaration], *, phase: str = "migrate", validate: bool = True,
) -> Schema:
    for module, step, kind in steps:
        if kind != phase:
            continue
        try:
            await step(query)
        except Exception as error:
            location = getattr(module, "__file__", module.__name__)
            error.add_note(f"While replaying {location}.{step.__name__}")
            raise
    if validate:
        query.schema.validate()
    return query.schema


async def replay(*modules: ModuleType) -> Schema:
    """Apply each module's structural steps in declaration order."""
    return await replay_steps(StructuralQuery(Schema()), migration_steps(modules))
