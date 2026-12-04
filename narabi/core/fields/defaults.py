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


class Now(Factory):
    """Generate a timezone-aware UTC timestamp."""

    def __init__(self) -> None:
        super().__init__(partial(datetime.now, UTC))


class UUID4(Factory):
    """Generate a random UUID version 4."""

    def __init__(self) -> None:
        super().__init__(_uuid4_string)


def _uuid4_string() -> str:
    return str(uuid4())


def _uuid7_string() -> str:
    # RFC 9562 section 5.7. Use random data for both payload fields.
    milliseconds = time_ns() // 1_000_000
    timestamp_and_version = milliseconds << 80 | 7 << 76
    random_a = randbits(12) << 64
    variant_and_random_b = 0b10 << 62 | randbits(62)
    return str(UUID(int=timestamp_and_version | random_a | variant_and_random_b))


class UUID7(Factory):
    """Generate a UUID with a millisecond timestamp and a random payload."""

    def __init__(self) -> None:
        super().__init__(_uuid7_string)


def configure_defaults(cls: type, metadata: Mapping[str, Field]) -> None:
    for name in cls.__dict__.get("__annotations__", {}):
        default = vars(cls).get(name)
        if isinstance(default, Factory) and get_origin(metadata[name].type) is not ClassVar:
            setattr(cls, name, attrs.field(factory=default.function, kw_only=True))
