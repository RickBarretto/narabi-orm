"""Classification metadata and safe display of record fields.

Classify fields at declaration time so inventory and safe display use the
same metadata. Inventory can describe sensitive fields without reading rows.

Warnings
--------
Classification does not replace authorization or an explicit response
schema at an application boundary.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, cast

import attrs

from ..fields import CLASSIFICATIONS, Field


def classifications(field: Field) -> tuple[str, ...]:
    return tuple(cast(type, marker).__name__ for marker, *rest in field.markers if marker in CLASSIFICATIONS)


def redact_fields(metadata: Mapping[str, Field]) -> Callable[[type, list[attrs.Attribute[Any]]], list[attrs.Attribute[Any]]]:
    def transform(cls: type, attributes: list[attrs.Attribute[Any]]) -> list[attrs.Attribute[Any]]:
        return [
            field.evolve(repr=lambda value: "<redacted>")
            if field.repr and field.name in metadata and classifications(metadata[field.name])
            else field
            for field in attributes
        ]

    return transform
