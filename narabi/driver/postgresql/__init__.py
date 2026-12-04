"""Entry point for the bundled postgresql driver. Implementation lives in `backend`.

>>> from .backend import driver as implementation
>>> assert driver is implementation
"""

from .backend import PostgreSQLDriver, driver

__all__ = ['PostgreSQLDriver', 'driver']
