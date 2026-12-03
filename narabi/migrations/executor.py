"""Apply recorded structural migrations to SQLite."""

from collections.abc import Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from types import FunctionType, ModuleType
from uuid import uuid4

from ..database import Database, identifier
from ..schema import _field_sql
from .diff import _indexes
from .dsl import StructuralQuery
from .errors import MigrationError
from .preview import _index_sql, _table_sql
from .lookup import apply_lookup
from .replay import migration_steps, replay, replay_steps
from .schema import Schema, Table
from .sqlite import HISTORY_TABLE, sqlite_drift


@dataclass(frozen=True, slots=True)
class _DataStep:
    function: FunctionType
    kind: str
    schema: Schema
    location: str


@dataclass(frozen=True, slots=True)
class _Edit:
    before: Table | None
    after: Table | None
    origins: tuple[tuple[str, str], ...] = ()
    renames: tuple[tuple[str, str], ...] = ()

    @property
    def name(self):
        return (self.after or self.before).name

    @property
    def destructive(self):
        if self.before is None:
            return False
        if self.after is None or len(self.origins) < len(self.before.columns):
            return True
        old = {column.name: column.kind for column in self.before.columns}
        current = {column.name: column.kind for column in self.after.columns}
        return any(old[source] != current[destination] for destination, source in self.origins)


class _RecordingQuery(StructuralQuery):
    def __init__(self, schema):
        super().__init__(schema)
        self.edits: list[_Edit] = []

    @asynccontextmanager
    async def create(self, name):
        async with super().create(name) as builder:
            yield builder
        self.edits.append(_Edit(None, self.schema.table(name)))

    @asynccontextmanager
    async def table(self, name):
        async with super().table(name) as editor:
            before = self.schema.table(name)
            yield editor
        after = self.schema.table(name)
        origins = tuple(editor._origins.items())
        if before != after or origins != tuple((column.name, column.name) for column in before.columns):
            self.edits.append(_Edit(before, after, origins, tuple(editor._stored_renames)))

    def drop(self, name):
        try:
            before = self.schema.table(name)
        except KeyError as error:
            raise ValueError(f"Unknown table {name!r}") from error
        super().drop(name)
        self.edits.append(_Edit(before, None))


def _renamed_table(edit):
    previous = edit.before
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


async def _native_alter(database, before, after, edit):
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

    existing_indexes, desired_indexes = _indexes(before), _indexes(after)
    for name, index in existing_indexes.items():
        if desired_indexes.get(name) != index:
            await database.execute(f"DROP INDEX {identifier(name)}")
    for column in new_columns:
        definition = _field_sql(column._definition(), "sqlite")
        await database.execute(f"ALTER TABLE {identifier(after.name)} ADD COLUMN {definition}")
    for name, index in desired_indexes.items():
        if existing_indexes.get(name) != index:
            await database.execute(_index_sql(after.name, index, name=name))
    return True


async def _rebuild(database, edit):
    before, after = edit.before, edit.after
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
    create, = _table_sql(replace(after, name=temporary_name, indexes=()), "sqlite")
    await database.execute(create)
    retained = [identifier(column.name) for column in after.columns if column.name in origins]
    if retained:
        names = ", ".join(retained)
        await database.execute(f"INSERT INTO {temporary} ({names}) SELECT {names} FROM {table}")
    else:
        target = identifier(after.columns[0].name)
        await database.execute(f"INSERT INTO {temporary} ({target}) SELECT NULL FROM {table}")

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

    await database.execute(f"DROP TABLE {table}")
    await database.execute(f"ALTER TABLE {temporary} RENAME TO {table}")
    for name, index in _indexes(after).items():
        await database.execute(_index_sql(after.name, index, name=name))
    if sequence:
        updated = await database.execute(
            "UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = ?", (sequence[0][0], after.name),
        )
        if not updated:
            await database.execute(
                "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (after.name, sequence[0][0]),
            )


async def _apply_edit(database, edit):
    if edit.before is None:
        for statement in _table_sql(edit.after, "sqlite"):
            await database.execute(statement)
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


def _require_backend(database):
    if database.backend not in ("sqlite", "postgresql"):
        raise MigrationError(f"Unsupported migration backend {database.backend!r}")


@asynccontextmanager
async def _migration_transaction(database):
    _require_backend(database)
    async with database.transaction(_migration=True):
        if database.backend == "postgresql":
            await database.execute(
                "SELECT pg_advisory_xact_lock(hashtext(current_database()), "
                "hashtext(current_schema() || ':narabi:migrations'))",
                fetch=True,
            )
        yield


async def _drift(database, expected):
    if database.backend == "postgresql":
        from .postgresql import postgresql_drift

        return await postgresql_drift(database, expected)
    return await sqlite_drift(database, expected)


async def _prepare(modules, previous, *, allow_destructive):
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
    names = [table.name for table in existing.tables] + [edit.name for edit in edits]
    if any(name.casefold() == HISTORY_TABLE for name in names):
        raise MigrationError(f"The table {HISTORY_TABLE!r} is reserved for migration history")
    for edit in edits:
        if edit.destructive and not allow_destructive:
            raise MigrationError(f"{edit.name}: destructive migration requires allow_destructive=True")


async def _run_data_step(database, step):
    from .historical import HistoricalQuery

    query = HistoricalQuery(database, step.schema, readonly=step.kind == "verify")
    try:
        passed = await step.function(query)
        if step.kind == "verify" and passed is not True:
            raise MigrationError(f"{step.location}: migration verification failed")
    except Exception as error:
        error.add_note(f"While executing @{step.kind} step {step.location}")
        raise
    finally:
        query.close()


async def _execute(database, existing, desired, actions, *, before_edit=None):
    backend = "PostgreSQL" if database.backend == "postgresql" else "SQLite"
    if await _drift(database, existing):
        raise MigrationError(f"Live {backend} schema differs from the supplied migration history")
    deferred = []
    if database.backend == "postgresql":
        from .postgres_executor import apply_postgresql_edit, finish_postgresql_edits
    for action in actions:
        if isinstance(action, _DataStep):
            await _run_data_step(database, action)
            continue
        if before_edit is not None:
            await before_edit(action)
        if database.backend == "postgresql":
            await apply_postgresql_edit(database, action, deferred=deferred)
        else:
            await _apply_edit(database, action)
        await apply_lookup(database, action.before, action.after)
    if database.backend == "postgresql":
        await finish_postgresql_edits(database, deferred)
    elif await database.execute("PRAGMA foreign_key_check", fetch=True):
        raise MigrationError("Migration would leave broken SQLite foreign keys")
    if await _drift(database, desired):
        raise MigrationError(f"{backend} migration did not produce the replayed schema")


async def apply_migrations(
    database: Database, *modules: ModuleType,
    previous: Iterable[ModuleType] = (), allow_destructive: bool = False,
) -> Schema:
    """Apply migration modules with caller-supplied history."""
    _require_backend(database)
    plan = await _prepare(modules, previous, allow_destructive=allow_destructive)
    async with _migration_transaction(database):
        await _execute(database, *plan)
    return plan[1]
