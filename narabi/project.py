"""Public project configuration imports.

>>> from narabi.core.project.config import Project as original
>>> assert Project is original
"""

from .core.project.config import Project

__all__ = ["Project"]
