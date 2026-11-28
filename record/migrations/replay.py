"""Reconstruct a schema from structural migration steps."""

from types import FunctionType, ModuleType

from .dsl import StructuralQuery
from .schema import Schema


async def replay(*modules: ModuleType) -> Schema:
    """Apply each module's structural steps in declaration order."""
    query = StructuralQuery(Schema())
    for module in modules:
        if not isinstance(module, ModuleType):
            raise TypeError("replay() expects imported migration modules")

        seen: set[FunctionType] = set()
        for step in tuple(vars(module).values()):
            if (
                not isinstance(step, FunctionType)
                or step.__module__ != module.__name__
                or getattr(step, "_record_migration_kind", None) != "migrate"
                or step in seen
            ):
                continue
            seen.add(step)
            try:
                await step(query)
            except Exception as error:
                error.add_note(f"While replaying {module.__name__}.{step.__name__}")
                raise
    query.schema.validate()
    return query.schema
