"""Compatibility imports for `narabi.models.soft_delete`.

Implementation lives in `narabi.core.models.soft_delete`.

>>> from narabi.core.models.soft_delete import DELETED_AT as original
>>> assert DELETED_AT is original
"""

from narabi.core.models.soft_delete import DELETED_AT as DELETED_AT
from narabi.core.models.soft_delete import WithDeleted as WithDeleted
from narabi.core.models.soft_delete import set_deleted as set_deleted
