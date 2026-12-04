"""Compatibility imports for `narabi.migrations.decorators`.

Implementation lives in `narabi.core.migrations.decorators`.

>>> from narabi.core.migrations.decorators import migrate as original
>>> assert migrate is original
"""

from narabi.core.migrations.decorators import migrate as migrate
from narabi.core.migrations.decorators import rollback as rollback
from narabi.core.migrations.decorators import seed as seed
from narabi.core.migrations.decorators import transform as transform
from narabi.core.migrations.decorators import verify as verify
