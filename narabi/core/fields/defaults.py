"""Application-side defaults evaluated for each new model instance.

Factories evaluate defaults for each new instance. A timestamp or random
identifier is therefore generated when the record is constructed, even
when no database is configured. Database-generated IDs follow a separate
persistence path.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from functools import partial
from secrets import randbits
from time import time_ns
from typing import Callable, ClassVar, get_origin
from uuid import UUID, uuid4

import attrs

from .markers import Field


@attrs.frozen(slots=False)
class Factory:
    """Call a zero-argument function when a field is omitted."""

    function: Callable[[], object]


@attrs.frozen(slots=False, match_args=False)
class Now(Factory):
    """Generate a timezone-aware UTC timestamp."""

    function: Callable[[], object] = attrs.field(
        factory=lambda: partial(datetime.now, UTC), init=False,
    )


def _uuid4_string() -> str:
    return str(uuid4())


@attrs.frozen(slots=False, match_args=False)
class UUID4(Factory):
    """Generate a random UUID version 4."""

    function: Callable[[], object] = attrs.field(default=_uuid4_string, init=False)


def _uuid7_string() -> str:
    # RFC 9562 section 5.7. Use random data for both payload fields.
    milliseconds = time_ns() // 1_000_000
    timestamp_and_version = milliseconds << 80 | 7 << 76
    random_a = randbits(12) << 64
    variant_and_random_b = 0b10 << 62 | randbits(62)
    return str(UUID(int=timestamp_and_version | random_a | variant_and_random_b))


@attrs.frozen(slots=False, match_args=False)
class UUID7(Factory):
    """Generate a UUID with a millisecond timestamp and a random payload."""

    function: Callable[[], object] = attrs.field(default=_uuid7_string, init=False)


def configure_defaults(cls: type, metadata: Mapping[str, Field]) -> None:
    for name in cls.__dict__.get("__annotations__", {}):
        default = vars(cls).get(name)
        if isinstance(default, Factory) and get_origin(metadata[name].type) is not ClassVar:
            setattr(cls, name, attrs.field(factory=default.function, kw_only=True))
