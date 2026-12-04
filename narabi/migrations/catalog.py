"""Compatibility imports for `narabi.migrations.catalog`.

Implementation lives in `narabi.core.migrations.catalog`.

>>> from narabi.core.migrations.catalog import CatalogColumn as original
>>> assert CatalogColumn is original
"""

from narabi.core.migrations.catalog import CatalogColumn as CatalogColumn
from narabi.core.migrations.catalog import CatalogTable as CatalogTable
from narabi.core.migrations.catalog import inspect_catalog as inspect_catalog
