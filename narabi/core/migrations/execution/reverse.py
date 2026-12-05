"""Reverse recorded structural migrations without discarding data implicitly."""

from collections.abc import Iterator, Sequence
from inspect import iscoroutinefunction
from pathlib import Path
from types import FunctionType, ModuleType
from typing import cast

import attrs

from ...database import Database, identifier
from ..diff import diff
from ..errors import MigrationError
from ..planning import _Action
from ..replay import _Declaration, migration_steps, replay_steps
from ..schema import Schema, Table
from .executor import (
    _DataStep,
    _Edit,
    _execute,
    _migration_transaction,
    _RecordingQuery,
    _require_backend,
    _validate_edits,
)
from .history import _TABLE, _load, _read, _sources, _verify


def _inverse(edits: Sequence[_Edit], name: str) -> list[_Edit]:
    result = []
    for edit in reversed(edits):
        changes_identity = False
        if edit.before is not None and edit.after is not None:
            before = {column.name: column.auto_increment for column in edit.before.columns}
            after = {column.name: column.auto_increment for column in edit.after.columns}
            changes_identity = any(before[old] != after[new] for new, old in edit.origins)
        if edit.destructive or changes_identity:
            raise MigrationError(f"{name}: cannot infer a data-preserving reversal; define @rollback")
        origins = tuple((source, target) for target, source in edit.origins)
        renames = tuple((new, old) for old, new in reversed(edit.renames))
        result.append(_Edit(edit.after, edit.before, origins, renames))
    return result


async def _protect_data(database: Database, edit: _Edit, name: str) -> None:
    if edit.before is None:
        return
    table = identifier(edit.name)
    if edit.after is None:
        rows = await database.execute(f"SELECT 1 FROM {table} LIMIT 1", fetch=True)
        if rows:
            raise MigrationError(f"{name}: rollback would drop populated table {edit.name!r}; define @rollback")
        return
    await _protect_columns(database, edit, name, table)


async def _protect_columns(database: Database, edit: _Edit, name: str, table: str) -> None:
    """Reject dropping populated columns during automatic rollback.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> assert run(_protect_columns(None, SimpleNamespace(origins=(), before=SimpleNamespace(columns=())), "initial", "notes")) is None
    """
    retained = {source for _, source in edit.origins}
    for column in (column for column in cast(Table, edit.before).columns if column.name not in retained):
        field = identifier(column.name)
        rows = await database.execute(f"SELECT 1 FROM {table} WHERE {field} IS NOT NULL LIMIT 1", fetch=True)
        if rows:
            raise MigrationError(
                f"{name}: rollback would drop populated column {edit.name}.{column.name}; define @rollback"
            )


@attrs.define(eq=False, repr=False, slots=False, match_args=False)
class _RollbackQuery(_RecordingQuery):
    _location: str = attrs.field(alias="name")
    _restoring_enums: bool = attrs.field(default=True, init=False)
    _data: list[tuple[int, _DataStep]] = attrs.field(factory=list, init=False)

    def data(self, function: FunctionType) -> None:
        if not iscoroutinefunction(function):
            raise TypeError("Rollback data steps must be async functions")
        step = _DataStep(function, "rollback", self.schema, f"{self._location}.{function.__name__}")
        self._data.append((len(self.edits), step))

    def actions(self) -> Iterator[_Action]:
        boundary = 0
        for stop, step in self._data:
            yield from self.edits[boundary:stop]
            yield step
            boundary = stop
        yield from self.edits[boundary:]


# The rollback needs both schemas, the recorded declarations, and the forward edits.
async def _reverse_file(  # noqa: PLR0913
    database: Database, schemas: tuple[Schema, Schema], name: str, declarations: Sequence[_Declaration],
    forward_edits: Sequence[_Edit], *, allow_destructive: bool,
) -> None:
    """Apply the explicit rollback or derive a data-preserving inverse.

    Examples
    --------

        >>> from asyncio import run
        >>> assert run(_reverse_file(None, (Schema(), Schema()), "first", [(None, None, "seed")], [],
        ...                       allow_destructive=False))
        Traceback (most recent call last):
        ...
        narabi.core.migrations.errors.MigrationError: first: data migrations require an explicit @rollback
    """
    existing, desired = schemas
    rollback_steps = tuple(step for step in declarations if step[2] == "rollback")
    if rollback_steps:
        query = _RollbackQuery(existing, name)
        result = await replay_steps(query, reversed(rollback_steps), phase="rollback")
        if diff(desired, result, allow_drop_add=True) or any(
            (table.lookup, table.retired) != (result.table(table.name).lookup, result.table(table.name).retired)
            for table in desired.tables
        ):
            raise MigrationError(f"{name}: explicit rollback did not restore the previous schema")
        _validate_edits(existing, query.edits, allow_destructive=allow_destructive)
        await _execute(database, existing, desired, query.actions())
    else:
        if any(kind in ("transform", "seed") for _, _, kind in declarations):
            raise MigrationError(f"{name}: data migrations require an explicit @rollback")
        edits = _inverse(forward_edits, name)
        await _execute(
            database, existing, desired, edits,
            before_edit=lambda edit, name=name: _protect_data(database, edit, name),
        )


async def _replay_boundaries(
    modules: Sequence[ModuleType],
) -> tuple[_RecordingQuery, list[tuple[Schema, int]], list[tuple[_Declaration, ...]]]:
    """Record the schema and edit boundary after every applied file.

    Examples
    --------

        >>> from asyncio import run
        >>> _, states, steps = run(_replay_boundaries([]))
        >>> states, steps
        ([(Schema(tables=()), 0)], [])
    """
    recorded = _RecordingQuery(Schema())
    states = [(recorded.schema, 0)]
    file_steps = [tuple(migration_steps((module,))) for module in modules]
    for declaration in file_steps:
        await replay_steps(recorded, declaration, validate=False)
        states.append((recorded.schema, len(recorded.edits)))
    return recorded, states, file_steps


async def rollback_migrations(
    database: Database, *paths: str | Path, steps: int = 1,
    allow_destructive: bool = False,
) -> Schema:
    """Reverse the latest applied files in a single transaction."""
    _require_backend(database)
    if type(steps) is not int or steps < 1:
        raise ValueError("steps must be a positive integer")
    sources = _sources(paths)
    async with _migration_transaction(database):
        applied = await _read(database)
        _verify(applied, sources)
        if steps > len(applied):
            raise MigrationError(f"Cannot roll back {steps} migrations; only {len(applied)} applied")

        boundary = len(applied) - steps
        marker = await database.execute(
            f"SELECT checksum FROM {_TABLE} WHERE position = 0", fetch=True,
        )
        if marker and boundary < int(marker[0][0]):
            raise MigrationError("Cannot roll back across a loaded snapshot baseline")
        with _load(sources[:len(applied)]) as modules:
            recorded, states, file_steps = await _replay_boundaries(modules)

            for index in range(len(modules) - 1, boundary - 1, -1):
                existing, stop = states[index + 1]
                desired, start = states[index]
                name = applied[index].name
                declarations = file_steps[index]
                await _reverse_file(database, (existing, desired), name, declarations, recorded.edits[start:stop],
                                    allow_destructive=allow_destructive)

                await database.execute(
                    f"DELETE FROM {_TABLE} WHERE position = {database.placeholder}", (applied[index].position,),
                )
    return states[boundary][0]
