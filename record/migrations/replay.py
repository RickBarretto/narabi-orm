"""Reconstruct a schema from structural migration steps."""

from types import FunctionType, ModuleType

from .dsl import StructuralQuery
from .schema import Schema


def migration_steps(modules):
    for module in modules:
        if not isinstance(module, ModuleType):
            raise TypeError("replay() expects imported migration modules")
        seen: set[FunctionType] = set()
        for step in tuple(vars(module).values()):
            if not isinstance(step, FunctionType) or step.__module__ != module.__name__ or step in seen:
                continue
            kind = getattr(step, "_record_migration_kind", None)
            if kind is not None:
                seen.add(step)
                yield module, step, kind


async def replay_steps(query, steps, *, phase="migrate", validate=True):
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
