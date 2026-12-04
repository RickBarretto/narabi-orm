"""Apply recorded schema edits using SQLite DDL.

Use native SQLite edits when they can express the change. Other edits
use a table rebuild that copies rows and restores relevant catalog details
inside the migration transaction.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, cast
from uuid import uuid4

from ...core._sql import identifier
from ...core.migrations.diff import _indexes
from ...core.migrations.errors import MigrationError
from ...core.migrations.preview import _index_sql, _table_sql
from ...core.schema.definitions import _field_sql
from . import driver

if TYPE_CHECKING:
    from ...core.database import Database
    from ...core.migrations.planning import _Edit
    from ...core.migrations.schema import Column, Table


def _renamed_table(edit: _Edit) -> Table:
    """Describe the previous table after applying its physical column renames.

    Examples
    --------

        >>> from ...core.migrations.planning import _Edit
        >>> from ...core.migrations.schema import Column, Table
        >>> notes = Table("notes", (Column("id", "integer", primary=True),))
        >>> edit = _Edit(notes, None, renames=(("id", "note_id"),))
        >>> _renamed_table(edit).columns[0].name
        'note_id'
    """
    previous = cast("Table", edit.before)
    names = {column.name: column.name for column in previous.columns}
    for old, new in edit.renames:
        names = {original: new if current == old else current for original, current in names.items()}
    columns = []
    for column in previous.columns:
        reference = column.references
        if reference is not None and reference.table == previous.name:
            reference = replace(reference, field=names.get(reference.field, reference.field))
        columns.append(replace(column, name=names[column.name], references=reference))
    indexes = tuple(
        replace(index, fields=tuple(names[field] for field in index.fields))
        for index in previous.indexes
    )
    return replace(previous, columns=tuple(columns), indexes=indexes)


async def _native_alter(database: Database, before: Table, after: Table, edit: _Edit) -> bool:
    """Apply compatible additions and index changes using native SQLite DDL.

    Examples
    --------

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> from ...core.migrations.planning import _Edit
        >>> from ...core.migrations.schema import Column, Table
        >>> db = Database("sqlite", ":memory:")
        >>> notes = Table("notes", (Column("id", "integer", primary=True),))

        >>> with_title = replace(notes, columns=notes.columns + (Column("title", "text"),))
        >>> edit = _Edit(notes, with_title, (("id", "id"),))
        >>> run(_native_alter(db, notes, with_title, edit))
        False
    """
    if before.checks != after.checks or len(edit.origins) != len(before.columns):
        return False
    previous = {column.name: column for column in before.columns}
    current = {column.name: column for column in after.columns}
    if any(current.get(name) != column for name, column in previous.items()):
        return False
    new_columns = [column for column in after.columns if column.name not in previous]
    if any(
        column.primary or column.unique or (not column.nullable and column.default is None)
        or (column.references is not None and column.default is not None)
        for column in new_columns
    ):
        return False

    await _apply_native_changes(database, before, after, new_columns)
    return True


async def _apply_native_changes(database: Database, before: Table, after: Table, new_columns: Iterable[Column]) -> None:
    """Apply native column additions between index drops and creates.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> from ...core.migrations.schema import Column, Table
        >>> database = AsyncMock()
        >>> table = Table("notes", (Column("id", "integer"),))
        >>> run(_apply_native_changes(database, table, table, (Column("title", "text", nullable=True),)))
        >>> database.execute.await_args.args
        ('ALTER TABLE "notes" ADD COLUMN "title" TEXT',)
    """
    existing_indexes, desired_indexes = _indexes(before), _indexes(after)
    for name in (name for name, index in existing_indexes.items() if desired_indexes.get(name) != index):
        await database.execute(f"DROP INDEX {identifier(name)}")
    for column in new_columns:
        definition = _field_sql(column._definition(), driver)
        await database.execute(f"ALTER TABLE {identifier(after.name)} ADD COLUMN {definition}")
    additions = ((name, index) for name, index in desired_indexes.items() if existing_indexes.get(name) != index)
    for name, index in additions:
        await database.execute(_index_sql(after.name, index, name=name))


async def _copy_rebuilt_rows(database: Database, after: Table, table: str, temporary: str, origins: dict[str, str]) -> None:
    """Copy rows to the replacement SQLite table without filling new columns.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> from ...core.migrations.schema import Column, Table
        >>> database = AsyncMock()
        >>> notes = Table("notes", (Column("id", "integer"),))
        >>> run(_copy_rebuilt_rows(database, notes, '"notes"', '"temp"', {"id": "id"}))
        >>> database.execute.await_args.args
        ('INSERT INTO "temp" ("id") SELECT "id" FROM "notes"',)
    """
    retained = [identifier(column.name) for column in after.columns if column.name in origins]
    if retained:
        names = ", ".join(retained)
        await database.execute(f"INSERT INTO {temporary} ({names}) SELECT {names} FROM {table}")
    else:
        target = identifier(after.columns[0].name)
        await database.execute(f"INSERT INTO {temporary} ({target}) SELECT NULL FROM {table}")


async def _validate_rebuilt_values(database: Database, before: Table, after: Table, origins: dict[str, str], temporary: str) -> None:
    """Check only retained columns whose declared storage kind changed.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> from ...core.migrations.schema import Column, Table
        >>> database = AsyncMock()
        >>> notes = Table("notes", (Column("id", "integer"),))
        >>> run(_validate_rebuilt_values(database, notes, notes, {"id": "id"}, '"temp"'))
        >>> database.execute.await_count
        0
    """
    kinds = {"boolean": "integer", "integer": "integer", "real": "real", "text": "text", "datetime": "text"}
    former_kinds = {column.name: column.kind for column in before.columns}
    for column in after.columns:
        source = origins.get(column.name)
        if source is None or former_kinds[source] == column.kind:
            continue
        target = identifier(column.name)
        incompatible = await database.execute(
            f"SELECT 1 FROM {temporary} WHERE {target} IS NOT NULL AND typeof({target}) <> ? LIMIT 1",
            (kinds[column.kind],), fetch=True,
        )
        if incompatible:
            raise MigrationError(f"{after.name}.{column.name}: existing values cannot be converted to {column.kind}")


async def _restore_sequence(database: Database, name: str, sequence: Sequence[tuple[int]]) -> None:
    """Keep the former sequence when the same identity column was retained.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> database = AsyncMock()
        >>> run(_restore_sequence(database, "notes", []))
        >>> database.execute.await_count
        0
    """
    if sequence:
        updated = await database.execute(
            "UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = ?", (sequence[0][0], name),
        )
        if not updated:
            await database.execute(
                "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, sequence[0][0]),
            )


async def _rebuild(database: Database, edit: _Edit) -> None:
    """Copy retained data through a temporary table before restoring the original name.

    Examples
    --------

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> from ...core.migrations.planning import _Edit
        >>> from ...core.migrations.schema import Column, Table
        >>> db = Database("sqlite", ":memory:")
        >>> notes = Table("notes", (Column("id", "integer", primary=True),))

        >>> before = replace(notes, columns=notes.columns + (Column("title", "text"),))
        >>> async def rebuild_notes():
        ...     async with db.transaction():
        ...         await apply_sqlite_edit(db, _Edit(None, before))
        ...         await db.execute("INSERT INTO notes VALUES (1, 'draft')")
        ...         await _rebuild(db, _Edit(before, notes, (("id", "id"),)))
        ...         return await db.execute("SELECT * FROM notes", fetch=True)
        >>> tuple(run(rebuild_notes())[0])
        (1,)
    """
    before, after = cast("Table", edit.before), cast("Table", edit.after)
    table = identifier(after.name)
    triggers = await database.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'trigger' AND tbl_name = ?",
        (after.name,), fetch=True,
    )
    if triggers:
        raise MigrationError(f"{after.name}: table rebuild requires explicit trigger handling")

    old_identity = next((column for column in before.columns if column.auto_increment), None)
    new_identity = next((column for column in after.columns if column.auto_increment), None)
    origins = dict(edit.origins)
    sequence = []
    if old_identity is not None and new_identity is not None and origins.get(new_identity.name) == old_identity.name:
        sequence = await database.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = ?", (after.name,), fetch=True,
        )

    temporary_name = f"_narabi_rebuild_{uuid4().hex}"
    temporary = identifier(temporary_name)
    create, = _table_sql(replace(after, name=temporary_name, indexes=()), driver)
    await database.execute(create)
    await _copy_rebuilt_rows(database, after, table, temporary, origins)

    await _validate_rebuilt_values(database, before, after, origins, temporary)

    await database.execute(f"DROP TABLE {table}")
    await database.execute(f"ALTER TABLE {temporary} RENAME TO {table}")
    for name, index in _indexes(after).items():
        await database.execute(_index_sql(after.name, index, name=name))
    await _restore_sequence(database, after.name, sequence)


async def _create_table(database: Database, table: Table) -> None:
    """Create a table and its indexes in SQLite.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> from ...core.migrations.schema import Column, Table
        >>> database = AsyncMock()
        >>> run(_create_table(database, Table("notes", (Column("id", "integer"),))))
        >>> database.execute.await_count
        1
    """
    for statement in _table_sql(table, driver):
        await database.execute(statement)


async def apply_sqlite_edit(database: Database, edit: _Edit) -> None:
    """Apply a create, drop, or alteration to SQLite.

    Examples
    --------

        >>> from asyncio import run
        >>> from ...core.database import Database
        >>> from ...core.migrations.planning import _Edit
        >>> from ...core.migrations.schema import Column, Table
        >>> db = Database("sqlite", ":memory:")
        >>> notes = Table("notes", (Column("id", "integer", primary=True),))

        >>> async def edit_notes():
        ...     async with db.transaction():
        ...         await apply_sqlite_edit(db, _Edit(None, notes))
        ...         await apply_sqlite_edit(db, _Edit(notes, None))
        ...         return await db.execute("PRAGMA table_info(notes)", fetch=True)
        >>> run(edit_notes())
        []
    """
    if edit.before is None:
        await _create_table(database, cast("Table", edit.after))
        return
    if edit.after is None:
        await database.execute(f"DROP TABLE {identifier(edit.name)}")
        return
    for old, new in edit.renames:
        await database.execute(
            f"ALTER TABLE {identifier(edit.name)} RENAME COLUMN {identifier(old)} TO {identifier(new)}"
        )
    if not await _native_alter(database, _renamed_table(edit), edit.after, edit):
        await _rebuild(database, edit)
