"""Coordinate validation, lifecycle hooks, and table writes.

Example scenario: model_declaration_and_persistence
"""

from contextlib import nullcontext
from copy import deepcopy

from ..database import database_for
from .bulk import bulk_write, upsert_columns
from .lifecycle import assign_fields
from .optimistic import VERSION, StaleRecordError, write_target
from .row_writes import write_row
from .soft_delete import WithDeleted, set_deleted
from .state import restore_on_rollback
from .validation import ValidationError


def configure_writes(cls, prepare, aliases, hooks, *, clock):
    """Attach validated persistence operations to the declared table class.

    Example scenario: model_declaration_and_persistence
    """
    needs_transaction = cls._record_optimistic_lock or hooks.has_persistence_hooks

    def write_operation(database):
        """Wrap operations that need a transaction boundary.

        Example scenario: model_declaration_and_persistence
        """
        return database._operation() if needs_transaction else nullcontext()

    async def validated_values(instance, *, prepared=None):
        """Prepare validated storage values or raise the model validation error.

        Example scenario: model_declaration_and_persistence
        """
        values, result = await prepare(instance, prepared=prepared)
        if not result.valid:
            raise ValidationError(result.errors)
        return values

    _configure_creation(cls, validated_values)
    _configure_save(cls, validated_values, aliases, hooks, write_operation, clock)
    _configure_deletion(cls, hooks, write_operation)


def _configure_creation(cls, validated_values):
    """Attach individual creation and bulk writes.

    Example scenario: model_declaration_and_persistence
    """

    @classmethod
    async def create(cls, *, db=None, **values):
        """Construct and save a new row.

        Example scenario: model_declaration_and_persistence
        """
        instance = cls(**values)
        await instance.save(db=db)
        return instance

    @classmethod
    async def bulk_insert(cls, rows, *, db=None):
        """Insert validated constructor mappings and return the number of rows written.

        Example scenario: model_declaration_and_persistence
        """
        return await bulk_write(cls, rows, validated_values, db=db)

    @classmethod
    async def bulk_upsert(cls, rows, *, conflict, update, db=None):
        """Insert rows or update the specified fields when the conflict key matches.

        Example scenario: model_declaration_and_persistence
        """
        upsert = upsert_columns(cls, conflict, update)
        return await bulk_write(cls, rows, validated_values, db=db, upsert=upsert)

    cls.create = create
    cls.bulk_insert = bulk_insert
    cls.bulk_upsert = bulk_upsert


def _configure_save(cls, validated_values, aliases, hooks, write_operation, clock):
    """Attach validated updates and saves that dispatch lifecycle hooks.

    Example scenario: model_declaration_and_persistence
    """

    async def update(self, *, db=None, **values):
        """Assign constructor fields, save the record, and return it.

        Example scenario: model_declaration_and_persistence
        """
        for name in values:
            if name not in aliases:
                raise ValueError(f"Unknown field: {name}")
        for name, value in values.items():
            setattr(self, name, value)
        await self.save(db=db)
        return self

    async def save(self, *, db=None):
        """Validate and persist field values with lifecycle notifications.

        Example scenario: model_declaration_and_persistence
        """
        state = getattr(self, "_record_state", None)
        values = await validated_values(self)
        database = database_for(state, db)
        event = "create" if state is None else "update"
        async with write_operation(database):
            if hooks.has("before", "save", event):
                prepared = deepcopy(values)
                assign_fields(self, values)
                await hooks.run(self, "before", "save", event)
                values = await validated_values(self, prepared=prepared)
            await write_row(cls, self, state, values, database, clock=clock)
            if hooks.has_persistence_hooks:
                hooks.schedule_completion(database, self)
                await hooks.run(self, "after", event, "save")

    cls.update = update
    cls.save = save


def _configure_deletion(cls, hooks, write_operation):
    """Attach deletion, and restoration when logical deletion is enabled.

    Example scenario: model_declaration_and_persistence
    """
    soft_delete = cls._record_soft_delete

    async def remove(self, db, *, hard):
        """Delete a row and dispatch deletion hooks.

        Example scenario: model_declaration_and_persistence
        """
        state = getattr(self, "_record_state", None)
        if state is None:
            return False
        database = database_for(state, db)
        async with write_operation(database):
            await hooks.run(self, "before", "delete")
            if hard:
                affected = await _destroy_row(cls, self, state, database)
            else:
                affected = await set_deleted(self, True, db=database)
            if affected and hooks.has_persistence_hooks:
                hooks.schedule_completion(database, self)
                await hooks.run(self, "after", "delete")
            return affected

    async def delete(self, *, db=None):
        """Remove the record according to the model deletion policy.

        Example scenario: model_declaration_and_persistence
        """
        return await remove(self, db, hard=not soft_delete)

    async def destroy(self, *, db=None):
        """Permanently remove the record from storage.

        Example scenario: model_declaration_and_persistence
        """
        return await remove(self, db, hard=True)

    cls.delete = delete
    if soft_delete:
        cls.destroy = destroy
        _configure_restoration(cls, hooks, write_operation)


def _configure_restoration(cls, hooks, write_operation):
    """Attach the operation that restores soft-deleted records.

    Example scenario: model_declaration_and_persistence
    """

    async def restore(self, *, db=None):
        """Restore a logically deleted record to normal queries.

        Example scenario: model_declaration_and_persistence
        """
        state = getattr(self, "_record_state", None)
        if state is None:
            return False
        database = database_for(state, db)
        async with write_operation(database):
            affected = await set_deleted(self, False, db=database)
            if affected and hooks.has_persistence_hooks:
                hooks.schedule_completion(database, self)
            return affected

    cls.restore = restore
    cls.with_deleted = WithDeleted()


async def _destroy_row(model, instance, state, database):
    """Delete the stored row and clear persistence state on the instance.

    Example scenario: model_declaration_and_persistence
    """
    key = model._record_key
    automatic = model._record_automatic_key is not None
    optimistic_lock = model._record_optimistic_lock
    condition, target = write_target(model, state, database)
    affected = await database.execute(f"DELETE FROM {model._record_table} WHERE {condition}", target)
    if optimistic_lock and not affected:
        raise StaleRecordError(model)
    managed = {VERSION: instance.version} if optimistic_lock else None
    restore_on_rollback(instance, database, state, key, getattr(instance, key), managed)
    instance._record_state = None
    if optimistic_lock:
        assign_fields(instance, {VERSION: None})
    if automatic:
        assign_fields(instance, {key: None})
    return bool(affected)
