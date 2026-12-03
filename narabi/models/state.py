"""Track loaded values and restore in-memory state when a write rolls back.

Example scenario: model_declaration_and_persistence
"""

from copy import deepcopy

import attrs

from ..database import Database, database_for
from ..relations.references import clear_relationship_cache, field_value
from .lifecycle import assign_fields


@attrs.frozen
class PersistenceState:
    """Store the database, saved primary key, and original field values.

    Example scenario: model_declaration_and_persistence
    """
    database: Database
    key: object
    original: dict


def field_values(instance, names):
    """Read model fields without following reference descriptors.

    Example scenario: model_declaration_and_persistence
    """
    return {name: field_value(instance, name) for name in names}


def restore_on_rollback(instance, database, state, key, value, managed=None):
    """Restore the saved snapshot, key, and managed fields on rollback.

    Example scenario: model_declaration_and_persistence
    """
    def restore():
        """Restore the in-memory values on rollback.

        Example scenario: model_declaration_and_persistence
        """
        instance._record_state = state
        assign_fields(instance, {key: value})
        if managed:
            assign_fields(instance, managed)

    database._on_rollback(restore)


def configure_state(cls):
    """Expose the current snapshot and support refreshing a record.

    Example scenario: model_declaration_and_persistence
    """
    names = cls._record_fields

    @property
    def persisted(self):
        """Report whether the instance represents a saved row.

        Example scenario: model_declaration_and_persistence
        """
        return getattr(self, "_record_state", None) is not None

    @property
    def changes(self):
        """Return saved and current values for each changed field.

        Example scenario: model_declaration_and_persistence
        """
        state = getattr(self, "_record_state", None)
        if state is None:
            return {}
        return {
            name: (deepcopy(state.original[name]), deepcopy(value))
            for name, value in field_values(self, names).items()
            if value != state.original[name]
        }

    @property
    def changed(self):
        """Report whether field values differ from the saved snapshot.

        Example scenario: model_declaration_and_persistence
        """
        state = getattr(self, "_record_state", None)
        return state is not None and field_values(self, names) != state.original

    def discard_changes(self):
        """Restore the saved field values in memory.

        Example scenario: model_declaration_and_persistence
        """
        state = getattr(self, "_record_state", None)
        if state is not None:
            assign_fields(self, deepcopy(state.original))

    cls.persisted = persisted
    cls.changed = changed
    cls.changes = changes
    cls.discard_changes = discard_changes
    _configure_refresh(cls)


def _configure_refresh(cls):
    """Refresh a record by its saved key and preserve the rollback snapshot.

    Example scenario: model_declaration_and_persistence
    """
    key = cls._record_key
    names = cls._record_fields
    soft_delete = cls._record_soft_delete

    async def refresh(self, *, db=None):
        """Reload the saved row using its database and key.

        Example scenario: model_declaration_and_persistence
        """
        state = getattr(self, "_record_state", None)
        if state is None:
            raise LookupError("Cannot refresh an unsaved record")
        database = database_for(state, db)
        if soft_delete:
            fresh = await type(self).where(db=database, **{key: state.key}).with_deleted.first()
        else:
            fresh = await type(self).find(state.key, db=database)
        if fresh is None:
            raise LookupError("The saved record no longer exists")
        previous = field_values(self, names)

        def restore():
            """Restore the in-memory values on rollback.

            Example scenario: model_declaration_and_persistence
            """
            assign_fields(self, previous)
            self._record_state = state

        database._on_rollback(restore)
        assign_fields(self, field_values(fresh, names))
        self._record_state = fresh._record_state
        clear_relationship_cache(self)

    cls.refresh = refresh
