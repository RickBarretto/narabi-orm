"""Compatibility imports for `narabi.models.enums`.

Implementation lives in `narabi.core.models.enums`.

>>> from narabi.core.models.enums import EnumBinding as original
>>> assert EnumBinding is original
"""

from narabi.core.models.enums import EnumBinding as EnumBinding
from narabi.core.models.enums import EnumLookup as EnumLookup
from narabi.core.models.enums import EnumMappingError as EnumMappingError
from narabi.core.models.enums import bind_enum as bind_enum
from narabi.core.models.enums import declare_enum as declare_enum
from narabi.core.models.enums import enum_ids as enum_ids
from narabi.core.models.enums import resolve_bindings as resolve_bindings
