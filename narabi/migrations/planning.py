"""Record migration edits and validate their shape before execution.

Example scenario: sqlite_migration_edits
"""

from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import FunctionType

from .dsl import StructuralQuery
from .errors import MigrationError
from .replay import migration_steps, replay, replay_steps
from .schema import Schema, Table
from .sqlite import HISTORY_TABLE


@dataclass(frozen=True, slots=True)
class _DataStep:
    """Pair a historical data callback with the schema it can access.

    Example scenario: sqlite_migration_edits
    """
    function: FunctionType
    kind: str
    schema: Schema
    location: str


@dataclass(frozen=True, slots=True)
class _Edit:
    """Describe the before and after shape of a recorded table edit.

    Example scenario: sqlite_migration_edits
    """
    before: Table | None
    after: Table | None
    origins: tuple[tuple[str, str], ...] = ()
    renames: tuple[tuple[str, str], ...] = ()

    @property
    def name(self):
        """Return the affected table name.

        Example scenario: sqlite_migration_edits
        """
        return (self.after or self.before).name

    @property
    def destructive(self):
        """Identify column removals and storage type changes.

        Example scenario: sqlite_migration_edits
        """
        if self.before is None:
            return False
        if self.after is None or len(self.origins) < len(self.before.columns):
            return True
        old = {column.name: column.kind for column in self.before.columns}
        current = {column.name: column.kind for column in self.after.columns}
        return any(old[source] != current[destination] for destination, source in self.origins)


class _RecordingQuery(StructuralQuery):
    """Record schema edits while replaying migration declarations.

    Example scenario: sqlite_migration_edits
    """
    def __init__(self, schema):
        """Begin recording edits against an existing schema.

        Example scenario: sqlite_migration_edits
        """
        super().__init__(schema)
        self.edits: list[_Edit] = []

    @asynccontextmanager
    async def create(self, name):
        """Record a newly declared table.

        Example scenario: sqlite_migration_edits
        """
        async with super().create(name) as builder:
            yield builder
        self.edits.append(_Edit(None, self.schema.table(name)))

    @asynccontextmanager
    async def table(self, name):
        """Record an alteration and the origins of retained columns.

        Example scenario: sqlite_migration_edits
        """
        async with super().table(name) as editor:
            before = self.schema.table(name)
            yield editor
        after = self.schema.table(name)
        origins = tuple(editor._origins.items())
        if before != after or origins != tuple((column.name, column.name) for column in before.columns):
            self.edits.append(_Edit(before, after, origins, tuple(editor._stored_renames)))

    def drop(self, name):
        """Record a table removal.

        Example scenario: sqlite_migration_edits
        """
        try:
            before = self.schema.table(name)
        except KeyError as error:
            raise ValueError(f"Unknown table {name!r}") from error
        super().drop(name)
        self.edits.append(_Edit(before, None))


async def _prepare(modules, previous, *, allow_destructive):
    """Replay migration history and record the next batch without executing SQL.

    Example scenario: sqlite_migration_edits
    """
    existing = await replay(*previous)
    query = _RecordingQuery(existing)
    actions = []
    for module, step, kind in migration_steps(modules):
        if kind == "migrate":
            boundary = len(query.edits)
            await replay_steps(query, ((module, step, kind),), validate=False)
            actions.extend(query.edits[boundary:])
        elif kind in ("transform", "seed", "verify"):
            path = getattr(module, "__file__", module.__name__)
            actions.append(_DataStep(step, kind, query.schema, f"{path}.{step.__name__}"))
    desired = query.schema
    desired.validate()
    _validate_edits(existing, query.edits, allow_destructive=allow_destructive)
    return existing, desired, actions


def _validate_edits(existing, edits, *, allow_destructive):
    """Require explicit approval before applying destructive edits.

    Example scenario: sqlite_migration_edits
    """
    names = [table.name for table in existing.tables] + [edit.name for edit in edits]
    if any(name.casefold() == HISTORY_TABLE for name in names):
        raise MigrationError(f"The table {HISTORY_TABLE!r} is reserved for migration history")
    for edit in edits:
        if edit.destructive and not allow_destructive:
            raise MigrationError(f"{edit.name}: destructive migration requires allow_destructive=True")
