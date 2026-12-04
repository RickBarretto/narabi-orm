"""Compatibility imports for `narabi.migrations.replay`.

Implementation lives in `narabi.core.migrations.replay`.

>>> from narabi.core.migrations.replay import migration_steps as original
>>> assert migration_steps is original
"""

from narabi.core.migrations.replay import migration_steps as migration_steps
from narabi.core.migrations.replay import replay as replay
from narabi.core.migrations.replay import replay_steps as replay_steps
