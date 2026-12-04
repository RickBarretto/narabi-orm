"""Errors from planning or applying migrations."""


class MigrationError(RuntimeError):
    """A migration could not be applied to the live database."""
