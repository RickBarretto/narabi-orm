"""Managed UTC datetime fields and their database representation."""

from datetime import UTC, datetime

import attrs

from ..fields import Field


PERSISTENCE_TIMESTAMPS = ("created_at", "updated_at")


def utc_now() -> datetime:
    return datetime.now(UTC)


def add_managed_datetimes(cls, metadata, names):
    inherited = getattr(cls, "_record_managed_fields", ())
    annotations = dict(vars(cls).get("__annotations__", {}))
    for name in names:
        if name in vars(cls) or name in annotations or (name in metadata and name not in inherited):
            raise TypeError(f"{cls.__qualname__}.{name} is managed by Narabi")
        if name not in inherited:
            annotations[name] = datetime | None
            setattr(cls, name, attrs.field(init=False, default=None))
        metadata[name] = Field(datetime, nullable=True)
    if names:
        cls.__annotations__ = annotations


def decode_datetime(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise TypeError("Expected a datetime or ISO datetime string")
    if value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def encode_datetime(value, backend):
    if value is None:
        return None
    value = decode_datetime(value)
    return value.isoformat(timespec="microseconds") if backend == "sqlite" else value
