"""Apply structural edits using PostgreSQL DDL."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, cast

from ...core._sql import identifier
from ...core.migrations.diff import _indexes
from ...core.migrations.errors import MigrationError
from ...core.migrations.preview import _index_sql, _table_sql
from ...core.migrations.schema import Column, Reference
from ...core.schema.definitions import _field_sql, _reference_sql
from . import driver
from .drift import constraints, normalize_check

if TYPE_CHECKING:
    from ...core.database import Database
    from ...core.migrations.planning import _Edit
    from ...core.migrations.schema import Table
    from .drift import _Constraint

type ColumnChange = tuple[Column, Column, Column]
type ConstraintKey = tuple[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class _ForeignKey:
    table: str
    column: str
    reference: Reference


async def finish_postgresql_edits(database: Database, deferred: list[_ForeignKey]) -> None:
    for key in deferred:
        reference = key.reference
        await database.execute(
            f"ALTER TABLE {identifier(key.table)} ADD FOREIGN KEY ({identifier(key.column)}) "
            + _reference_sql(reference.table, reference.field, reference.on_delete)
        )
    deferred.clear()


def _physical_renames(edit: _Edit) -> Iterator[tuple[str, str]]:
    live = {column.name: column.name for column in cast("Table", edit.before).columns}
    retained = {source for _, source in edit.origins}
    for old, new in edit.renames:
        original = live.pop(old)
        live[new] = original
        if original in retained:
            yield old, new


def _rename_links(deferred: list[_ForeignKey], table: str, renames: Iterable[tuple[str, str]]) -> None:
    for old, new in renames:
        for position, key in enumerate(deferred):
            source = new if key.table == table and key.column == old else key.column
            target = key.reference
            if target.table == table and target.field == old:
                target = replace(target, field=new)
            deferred[position] = _ForeignKey(key.table, source, target)


def _column_changes(before: Table, after: Table, origins: Iterable[tuple[str, str]]) -> Iterator[ColumnChange]:
    old_columns = {column.name: column for column in before.columns}
    new_columns = {column.name: column for column in after.columns}
    names = {source: destination for destination, source in origins}
    for old, new in names.items():
        previous = old_columns[old]
        reference = previous.references
        if reference is not None and reference.table == before.name and reference.field in names:
            reference = replace(reference, field=names[reference.field])
        yield previous, replace(previous, name=new, references=reference), new_columns[new]


async def _drop_constraints(database: Database, table: str, keys: set[ConstraintKey], checks: Counter[str]) -> None:
    if not keys and not checks:
        return
    discovered = await constraints(database, table)
    seen = await _drop_discovered_constraints(database, table, discovered, keys, checks)
    if keys - seen or +checks:
        raise MigrationError(f"{table}: could not find the constraints required by the migration")


async def _drop_discovered_constraints(database: Database, table: str, discovered: Iterable[_Constraint], keys: set[ConstraintKey], checks: Counter[str]) -> set[ConstraintKey]:
    r"""Drop discovered constraints selected by key or check expression.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> key = ("u", ("title",))
        >>> unique = SimpleNamespace(name="books_title_key", kind="u", fields=("title",))
        >>> assert run(_drop_discovered_constraints(db, "books", [unique], {key}, Counter())) == {key}
        >>> db.execute.await_args.args[0]
        'ALTER TABLE "books" DROP CONSTRAINT "books_title_key"'
    """
    seen = set()
    for constraint in discovered:
        key = (constraint.kind, constraint.fields)
        if key not in keys and not _consume_check(constraint, checks):
            continue
        if key in keys:
            seen.add(key)
        await database.execute(
            f"ALTER TABLE {identifier(table)} DROP CONSTRAINT {identifier(constraint.name)}"
        )
    return seen


def _consume_check(constraint: _Constraint, checks: Counter[str]) -> bool:
    r"""Consume one occurrence of a matching catalog check.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> check = SimpleNamespace(kind="c", check="pages > 0")
        >>> remaining = Counter({normalize_check(check.check): 1})
        >>> [_consume_check(check, remaining), _consume_check(check, remaining)]
        [True, False]
    """
    if constraint.kind != "c":
        return False
    normalized = normalize_check(cast(str, constraint.check))
    if not checks[normalized]:
        return False
    checks[normalized] -= 1
    return True


async def _defer_incoming(database: Database, table: str, columns: set[str] | None, deferred: list[_ForeignKey]) -> None:
    if columns is not None and not columns:
        return
    rows = await database.execute(
        """
        SELECT source.relname, source_col.attname, c.conname, target_col.attname, c.confdeltype
        FROM pg_catalog.pg_constraint AS c
        JOIN pg_catalog.pg_class AS source ON source.oid = c.conrelid
        JOIN pg_catalog.pg_class AS target ON target.oid = c.confrelid
        JOIN pg_catalog.pg_namespace AS source_ns ON source_ns.oid = source.relnamespace
        JOIN pg_catalog.pg_namespace AS target_ns ON target_ns.oid = target.relnamespace
        JOIN pg_catalog.pg_attribute AS source_col
          ON source_col.attrelid = source.oid AND source_col.attnum = c.conkey[1]
        JOIN pg_catalog.pg_attribute AS target_col
          ON target_col.attrelid = target.oid AND target_col.attnum = c.confkey[1]
        WHERE c.contype = 'f' AND cardinality(c.conkey) = 1
          AND source_ns.nspname = current_schema() AND target_ns.nspname = current_schema()
          AND target.relname = %s
        ORDER BY source.relname, c.conname
        """,
        (table,), fetch=True,
    )
    for source, column, constraint, referenced, on_delete in rows:
        if columns is not None and referenced not in columns:
            continue
        await database.execute(f"ALTER TABLE {identifier(source)} DROP CONSTRAINT {identifier(constraint)}")
        reference = Reference(table, referenced, "restrict" if on_delete == "r" else None)
        deferred.append(_ForeignKey(source, column, reference))


async def _alter_column(database: Database, table: str, previous: Column, current: Column) -> None:
    column = identifier(current.name)
    alter = f"ALTER TABLE {identifier(table)} ALTER COLUMN {column}"
    await _drop_identity(database, alter, previous, current)
    await _alter_column_type_and_nullability(database, alter, column, previous, current)
    await _alter_column_defaults(database, alter, previous, current)
    await _add_identity(database, alter, table, column, (previous, current))
    await _add_column_constraints(database, table, column, previous, current)


async def _alter_column_type_and_nullability(database: Database, alter: str, column: str, previous: Column, current: Column) -> None:
    r"""Apply changes to the column type and its null constraint.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> old = Column("pages", "integer")
        >>> new = replace(old, nullable=True)
        >>> run(_alter_column_type_and_nullability(db, "ALTER COLUMN pages", "pages", old, new))
        >>> db.execute.await_args.args[0]
        'ALTER COLUMN pages DROP NOT NULL'
    """
    if previous.kind != current.kind:
        kind = driver.column_type(current.kind)
        await database.execute(f"{alter} TYPE {kind} USING {column}::{kind}")
    if previous.nullable != current.nullable:
        action = "DROP" if current.nullable else "SET"
        await database.execute(f"{alter} {action} NOT NULL")


async def _alter_column_defaults(database: Database, alter: str, previous: Column, current: Column) -> None:
    r"""Update or drop a column default.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> old = Column("pages", "integer", default=0)
        >>> run(_alter_column_defaults(db, "ALTER COLUMN pages", old, replace(old, default=None)))
        >>> db.execute.await_args.args[0]
        'ALTER COLUMN pages DROP DEFAULT'
    """
    if previous.default is not None and current.default is None:
        await database.execute(f"{alter} DROP DEFAULT")
    if current.default is not None and previous.default != current.default:
        await database.execute(f"{alter} SET DEFAULT {current.default}")


async def _drop_identity(database: Database, alter: str, previous: Column, current: Column) -> None:
    r"""Remove identity generation if the new column no longer needs it.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> old = Column("id", "integer", primary=True, auto_increment=True)
        >>> run(_drop_identity(db, "ALTER COLUMN id", old, replace(old, auto_increment=False)))
        >>> db.execute.await_args.args[0]
        'ALTER COLUMN id DROP IDENTITY'
    """
    if previous.auto_increment and not current.auto_increment:
        await database.execute(f"{alter} DROP IDENTITY")


async def _add_identity(database: Database, alter: str, table: str, column: str, columns: tuple[Column, Column]) -> None:
    r"""Add identity generation and advance past existing values.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> db = SimpleNamespace(execute=AsyncMock(side_effect=[None, [(4,)], None]))
        >>> old = Column("id", "integer", primary=True)
        >>> new = replace(old, auto_increment=True)
        >>> run(_add_identity(db, "ALTER COLUMN id", "books", "id", (old, new)))
        >>> db.execute.await_args.args[0]
        'ALTER COLUMN id RESTART WITH 5'
    """
    previous, current = columns
    if current.auto_increment and not previous.auto_increment:
        await database.execute(f"{alter} ADD GENERATED BY DEFAULT AS IDENTITY")
        rows = await database.execute(f"SELECT MAX({column}) FROM {identifier(table)}", fetch=True)
        next_value = max(1, (rows[0][0] or 0) + 1)
        await database.execute(f"{alter} RESTART WITH {next_value}")


async def _add_column_constraints(database: Database, table: str, column: str, previous: Column, current: Column) -> None:
    r"""Add primary or unique constraints newly requested for the column.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> old = Column("title", "text")
        >>> run(_add_column_constraints(db, "books", '"title"', old, replace(old, unique=True)))
        >>> db.execute.await_args.args[0]
        'ALTER TABLE "books" ADD UNIQUE ("title")'
    """
    if current.primary and not previous.primary:
        await database.execute(f"ALTER TABLE {identifier(table)} ADD PRIMARY KEY ({column})")
    if current.unique and not previous.unique:
        await database.execute(f"ALTER TABLE {identifier(table)} ADD UNIQUE ({column})")


async def apply_postgresql_edit(database: Database, edit: _Edit, *, deferred: list[_ForeignKey] | None=None) -> None:
    """Apply an edit, optionally saving new foreign keys until the batch finishes."""
    own_queue = deferred is None
    deferred = [] if own_queue else deferred
    before, after = edit.before, edit.after
    table = edit.name

    if before is None:
        after = cast("Table", after)
        columns = tuple(replace(column, references=None) for column in after.columns)
        for statement in _table_sql(replace(after, columns=columns), driver):
            await database.execute(statement)
        deferred.extend(
            _ForeignKey(table, column.name, column.references)
            for column in after.columns if column.references is not None
        )
    elif after is None:
        await _defer_incoming(database, table, None, deferred)
        await database.execute(f"DROP TABLE {identifier(table)}")
        deferred[:] = [key for key in deferred if key.table != table]
    else:
        await _edit_table(database, edit, deferred)

    if own_queue:
        await finish_postgresql_edits(database, deferred)


async def _obsolete_constraints(database: Database, table: str, removed: Iterable[str], changes: tuple[ColumnChange, ...], deferred: list[_ForeignKey]) -> tuple[set[ConstraintKey], set[str]]:
    """Defer incoming links and identify constraints replaced by an edit.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock, patch
        >>> old = Column("id", "integer", primary=True)
        >>> new = Column("id", "integer")
        >>> with patch("narabi.driver.postgresql.edits._defer_incoming", new_callable=AsyncMock) as defer:
        ...     drops, canceled = run(_obsolete_constraints(None, "notes", (), ((old, old, new),), []))
        ...     assert defer.await_args.args[2] == {"id"}
        >>> drops, canceled
        ({('p', ('id',))}, set())
    """
    affected = _affected_columns(removed, changes)
    await _defer_incoming(database, table, affected, deferred)
    pending = {key.column for key in deferred if key.table == table}
    canceled = set(removed)
    drops = set()
    drops.update(_removed_key_constraints(changes))
    for old, previous, current in changes:
        if previous.references != current.references:
            canceled.add(old.name)
            if previous.references is not None and old.name not in pending:
                drops.add(("f", (old.name,)))

    return drops, canceled


def _affected_columns(removed: Iterable[str], changes: tuple[ColumnChange, ...]) -> set[str]:
    r"""Identify columns whose incoming references need to be reconsidered.

    Examples
    --------

        >>> old = Column("id", "integer", primary=True)
        >>> new = replace(old, primary=False)
        >>> sorted(_affected_columns(["obsolete"], [(old, old, new)]))
        ['id', 'obsolete']
    """
    affected = set(removed)
    for old, previous, current in changes:
        if previous.kind != current.kind or (old.primary and not current.primary) or (old.unique and not current.unique):
            affected.add(old.name)
    return affected


def _removed_key_constraints(changes: tuple[ColumnChange, ...]) -> set[ConstraintKey]:
    r"""Identify key constraints dropped by a column edit.

    Examples
    --------

        >>> old = Column("title", "text", unique=True)
        >>> new = replace(old, unique=False)
        >>> _removed_key_constraints([(old, old, new)])
        {('u', ('title',))}
    """
    drops = set()
    for old, _previous, current in changes:
        if old.primary and not current.primary:
            drops.add(("p", (old.name,)))
        if old.unique and not current.unique:
            drops.add(("u", (old.name,)))
    return drops


async def _apply_columns(database: Database, table: str, changes: tuple[ColumnChange, ...], additions: Iterable[Column], deferred: list[_ForeignKey]) -> None:
    """Alter retained columns and add new columns before restoring their foreign keys.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> reference = Reference("users", "id")
        >>> author = Column("author_id", "integer", references=reference)
        >>> deferred = []
        >>> run(_apply_columns(db, "notes", (), (author,), deferred))
        >>> db.execute.await_args.args[0]
        'ALTER TABLE "notes" ADD COLUMN "author_id" INTEGER NOT NULL'
        >>> assert deferred == [_ForeignKey("notes", "author_id", reference)]
    """
    for _, previous, current in changes:
        await _alter_column(database, table, previous, current)
        if current.references is not None and previous.references != current.references:
            deferred.append(_ForeignKey(table, current.name, current.references))
    alter = f"ALTER TABLE {identifier(table)}"
    for column in additions:
        definition = _field_sql(replace(column, references=None)._definition(), driver)
        await database.execute(f"{alter} ADD COLUMN {definition}")
        if column.references is not None:
            deferred.append(_ForeignKey(table, column.name, column.references))



async def _edit_table(database: Database, edit: _Edit, deferred: list[_ForeignKey]) -> None:
    before, after = cast("Table", edit.before), cast("Table", edit.after)
    table = edit.name
    alter = f"ALTER TABLE {identifier(table)}"
    retained = {source for _, source in edit.origins}
    renamed = {source: target for target, source in edit.origins}
    removed = [column.name for column in before.columns if column.name not in retained]
    changes = tuple(_column_changes(before, after, edit.origins))

    drops, canceled = await _obsolete_constraints(database, table, removed, changes, deferred)
    original_checks = Counter(map(normalize_check, before.checks))
    final_checks = Counter(map(normalize_check, after.checks))
    await _drop_constraints(database, table, drops, original_checks - final_checks)
    retained_indexes = await _drop_obsolete_indexes(database, before, after, renamed, removed)
    for column in removed:
        await database.execute(f"{alter} DROP COLUMN {identifier(column)}")

    deferred[:] = [key for key in deferred if key.table != table or key.column not in canceled]
    renames = tuple(_physical_renames(edit))
    for old, new in renames:
        await database.execute(f"{alter} RENAME COLUMN {identifier(old)} TO {identifier(new)}")
    _rename_links(deferred, table, renames)

    additions = (column for column in after.columns if column.name not in renamed.values())
    await _apply_columns(database, table, changes, additions, deferred)

    await _add_checks_and_indexes(database, table, after, before, retained_indexes)


async def _drop_obsolete_indexes(database: Database, before: Table, after: Table, renamed: dict[str, str], removed: Iterable[str]) -> set[str]:
    r"""Drop indexes displaced by a table edit and return the retained names.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> from narabi.core.migrations.schema import Index, Table
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> column = Column("title", "text")
        >>> before = Table("books", (column,), indexes=(Index(("title",), name="titles"),))
        >>> run(_drop_obsolete_indexes(db, before, replace(before, indexes=()), {}, []))
        set()
        >>> db.execute.await_args.args[0]
        'DROP INDEX "titles"'
    """
    original_indexes = _indexes(before)
    final_indexes = _indexes(after)
    renamed_indexes = {
        name: replace(index, fields=tuple(renamed.get(field, field) for field in index.fields))
        for name, index in original_indexes.items()
    }
    retained = {
        name for name, index in renamed_indexes.items()
        if not set(original_indexes[name].fields).intersection(removed) and final_indexes.get(name) == index
    }
    for name in sorted(original_indexes.keys() - retained):
        await database.execute(f"DROP INDEX {identifier(name)}")
    return retained


async def _add_checks_and_indexes(database: Database, table: str, after: Table, before: Table, retained_indexes: set[str]) -> None:
    r"""Create a newly added check or index.

    Examples
    --------

        >>> from asyncio import run
        >>> from types import SimpleNamespace
        >>> from unittest.mock import AsyncMock
        >>> from narabi.core.migrations.schema import Table
        >>> db = SimpleNamespace(execute=AsyncMock())
        >>> before = Table("books", (Column("pages", "integer"),))
        >>> after = replace(before, checks=("pages > 0",))
        >>> run(_add_checks_and_indexes(db, "books", after, before, set()))
        >>> db.execute.await_args.args[0]
        'ALTER TABLE "books" ADD CHECK (pages > 0)'
    """
    original_checks = Counter(map(normalize_check, before.checks))
    final_checks = Counter(map(normalize_check, after.checks))
    new_checks = final_checks - original_checks
    alter = f"ALTER TABLE {identifier(table)}"
    for expression in after.checks:
        normalized = normalize_check(expression)
        if new_checks[normalized]:
            await database.execute(f"{alter} ADD CHECK ({expression})")
            new_checks[normalized] -= 1
    for name, index in _indexes(after).items():
        if name not in retained_indexes:
            await database.execute(_index_sql(table, index, name=name))
