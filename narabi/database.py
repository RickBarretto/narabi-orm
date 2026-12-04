"""Public database handles and database selection.

>>> from narabi import Database as PublicDatabase
>>> assert Database is PublicDatabase
"""

from .core.database import (
    Database as Database,
)
from .core.database import (
    database_for as database_for,
)
from .core.database import (
    default_database as default_database,
)
from .core.database import (
    identifier as identifier,
)
from .core.database import (
    use_database as use_database,
)
from .driver._optional import MissingDriverError as MissingDriverError
from .driver.sqlite.connection import SQLiteWALRuntimeError as SQLiteWALRuntimeError
