"""Record migration edits and validate their shape before execution.

Turn migration callbacks into a plan before applying changes. Structural
steps describe schema edits, while historical data steps run at their
recorded positions using the schema available at that point.
"""

from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import FunctionType, ModuleType
from typing import cast

from .dsl import StructuralQuery, TableBuilder, TableEditor
from .errors import MigrationError
from .replay import migration_steps, replay, replay_steps
from .schema import HISTORY_TABLE, Schema, Table


@dataclass(frozen=True, slots=True)
class _DataStep:
    """Pair a historical data callback with the schema it can access.

    Examples
    --------

        >>> async def verify_notes(query):
        ...     return True
        >>> step = _DataStep(verify_notes, "verify", Schema(), "initial.verify_notes")
        >>> step.function.__name__, step.schema.tables
        ('verify_notes', ())
    """
    function: FunctionType
    kind: str
    schema: Schema
    location: str


@dataclass(frozen=True, slots=True)
class _Edit:
    """Describe the before and after shape of a recorded table edit.

    Examples
    --------

        >>> from .schema import Column
        >>> notes = Table("notes", (Column("id", "integer", primary=True),))

        >>> edit = _Edit(notes, None)
        >>> edit.before.name, edit.after
        ('notes', None)
    """
    before: Table | None
    after: Table | None
    origins: tuple[tuple[str, str], ...] = ()
    renames: tuple[tuple[str, str], ...] = ()

    @property
    def name(self) -> str:
        """Return the affected table name.

        Examples
        --------

            >>> from .schema import Column
            >>> notes = Table("notes", (Column("id", "integer", primary=True),))

            >>> _Edit(None, notes).name
            'notes'
        """
        return cast(Table, self.after or self.before).name

    @property
    def destructive(self) -> bool:
        """Identify column removals and storage type changes.

        Examples
        --------

            >>> from .schema import Column
            >>> notes = Table("notes", (Column("id", "integer", primary=True),))

            >>> _Edit(None, notes).destructive, _Edit(notes, None).destructive
            (False, True)
        """
        if self.before is None:
            return False
        if self.after is None or len(self.origins) < len(self.before.columns):
            return True
        old = {column.name: column.kind for column in self.before.columns}
        current = {column.name: column.kind for column in self.after.columns}
        return any(old[source] != current[destination] for destination, source in self.origins)


type _Action = _Edit | _DataStep
type _Plan = tuple[Schema, Schema, list[_Action]]


class _RecordingQuery(StructuralQuery):
    """Record schema edits while replaying migration declarations.

    Examples
    --------

        >>> from asyncio import run
        >>> query = _RecordingQuery(Schema())

        >>> query.schema.tables, query.edits
        ((), [])
    """
    def __init__(self, schema: Schema) -> None:
        """Begin recording edits against an existing schema.

        Examples
        --------

            >>> from .schema import Column
            >>> notes = Table("notes", (Column("id", "integer", primary=True),))

            >>> schema = Schema((notes,))
            >>> query = _RecordingQuery(schema)
            >>> assert query.schema == schema and query.edits == []
        """
        super().__init__(schema)
        self.edits: list[_Edit] = []

    @asynccontextmanager
    async def create(self, name: str) -> AsyncGenerator[TableBuilder]:
        """Record a newly declared table.

        Examples
        --------

            >>> from asyncio import run
            >>> query = _RecordingQuery(Schema())

            >>> from narabi import Primary
            >>> async def create_notes(query):
            ...     async with query.create("notes") as notes:
            ...         notes.add("id", Primary[int])

            >>> run(create_notes(query))
            >>> query.edits[0].before is None
            True
        """
        async with super().create(name) as builder:
            yield builder
        self.edits.append(_Edit(None, self.schema.table(name)))

    @asynccontextmanager
    async def table(self, name: str) -> AsyncGenerator[TableEditor]:
        """Record an alteration and the origins of retained columns.

        Examples
        --------

            >>> from asyncio import run
            >>> query = _RecordingQuery(Schema())

            >>> from narabi import Primary
            >>> async def create_notes(query):
            ...     async with query.create("notes") as notes:
            ...         notes.add("id", Primary[int])

            >>> async def rename_id(query):
            ...     async with query.table("notes") as notes:
            ...         notes.rename("id", to="note_id")
            >>> run(create_notes(query))
            >>> run(rename_id(query))
            >>> query.edits[-1].origins
            (('note_id', 'id'),)
        """
        async with super().table(name) as editor:
            before = self.schema.table(name)
            yield editor
        after = self.schema.table(name)
        origins = tuple(editor._origins.items())
        if before != after or origins != tuple((column.name, column.name) for column in before.columns):
            self.edits.append(_Edit(before, after, origins, tuple(editor._stored_renames)))

    def drop(self, name: str) -> None:
        """Record a table removal.

        Examples
        --------

            >>> from .schema import Column
            >>> notes = Table("notes", (Column("id", "integer", primary=True),))

            >>> query = _RecordingQuery(Schema((notes,)))
            >>> query.drop("notes")
            >>> query.edits[-1].after is None
            True
        """
        try:
            before = self.schema.table(name)
        except KeyError as error:
            raise ValueError(f"Unknown table {name!r}") from error
        super().drop(name)
        self.edits.append(_Edit(before, None))


async def _prepare(
    modules: Iterable[ModuleType], previous: Iterable[ModuleType], *, allow_destructive: bool,
) -> _Plan:
    """Replay migration history and record the next batch without executing SQL.

    Examples
    --------

        >>> from asyncio import run
        >>> from narabi import Primary
        >>> from types import ModuleType
        >>> from . import migrate
        >>> module = ModuleType("initial")
        >>> @migrate
        ... async def initial(query):
        ...     async with query.create("notes") as notes:
        ...         notes.add("id", Primary[int])
        >>> initial.__module__ = module.__name__
        >>> module.initial = initial

        >>> existing, desired, actions = run(_prepare((module,), (), allow_destructive=False))
        >>> existing.tables, desired.table("notes").name, actions[0].destructive
        ((), 'notes', False)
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


def _validate_edits(existing: Schema, edits: Iterable[_Edit], *, allow_destructive: bool) -> None:
    """Require explicit approval before applying destructive edits.

    Examples
    --------

        >>> from .schema import Column
        >>> notes = Table("notes", (Column("id", "integer", primary=True),))

        >>> _validate_edits(Schema((notes,)), (_Edit(notes, None),), allow_destructive=False)
        Traceback (most recent call last):
        ...
        narabi.core.migrations.errors.MigrationError: notes: destructive migration requires allow_destructive=True
    """
    names = [table.name for table in existing.tables] + [edit.name for edit in edits]
    if any(name.casefold() == HISTORY_TABLE for name in names):
        raise MigrationError(f"The table {HISTORY_TABLE!r} is reserved for migration history")
    for edit in edits:
        if edit.destructive and not allow_destructive:
            raise MigrationError(f"{edit.name}: destructive migration requires allow_destructive=True")
