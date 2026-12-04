"""Model references, relationship declarations, and eager loading."""

from ..fields import Ref
from .references import Reference, StrictLoadingError

__all__ = ["Ref", "Reference", "StrictLoadingError"]
