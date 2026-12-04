"""Compatibility imports for `narabi.models.inflection`.

Implementation lives in `narabi.core.models.inflection`.

>>> from narabi.core.models.inflection import singular_model_name as original
>>> assert singular_model_name is original
"""

from narabi.core.models.inflection import singular_model_name as singular_model_name
from narabi.core.models.inflection import table_name as table_name
