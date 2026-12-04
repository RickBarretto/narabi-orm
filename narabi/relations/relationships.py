"""Compatibility imports for `narabi.relations.relationships`.

Implementation lives in `narabi.core.relations.relationships`.

>>> from narabi.core.relations.relationships import HasMany as original
>>> assert HasMany is original
"""

from narabi.core.relations.relationships import HasMany as HasMany
from narabi.core.relations.relationships import belongs_to as belongs_to
from narabi.core.relations.relationships import describe_join as describe_join
from narabi.core.relations.relationships import has_many as has_many
from narabi.core.relations.relationships import relationship_field as relationship_field
