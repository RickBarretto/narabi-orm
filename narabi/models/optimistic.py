"""Shared version checks for writes through loaded records."""

from ..database import identifier


VERSION = "version"


class StaleRecordError(LookupError):
    """The loaded record changed or disappeared before the write."""

    def __init__(self, model):
        super().__init__(f"{model.__name__} changed or was deleted since it was loaded")


def version_column(model):
    return identifier(model._record_columns[VERSION]) if model._record_optimistic_lock else None


def write_target(model, state, database):
    primary = identifier(model._record_columns[model._record_key])
    placeholder = database.placeholder
    condition = f"{primary} = {placeholder}"
    if (version := version_column(model)) is not None:
        return f"{condition} AND {version} = {placeholder}", (state.key, state.original[VERSION])
    return condition, (state.key,)
