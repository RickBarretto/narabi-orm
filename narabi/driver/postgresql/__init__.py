"""Entry point for the bundled postgresql driver. Implementation lives in `backend`."""

from .backend import PostgreSQLDriver, driver

__all__ = ['PostgreSQLDriver', 'driver']
