"""Entry point for the bundled sqlite driver. Implementation lives in `backend`.

>>> from .backend import driver as implementation
>>> assert driver is implementation
"""

from .backend import SQLiteDriver, driver
from .connection import SQLiteConnection

__all__ = ['SQLiteConnection', 'SQLiteDriver', 'driver']
