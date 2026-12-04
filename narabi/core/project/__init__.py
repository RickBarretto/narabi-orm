"""Project configuration.

>>> from pathlib import Path
>>> Project(Path("."), {}).backend
'sqlite'
"""

from .config import Project

__all__ = ["Project"]
