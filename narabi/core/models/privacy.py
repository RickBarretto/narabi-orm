"""Classification metadata and safe display of record fields.

Classify fields at declaration time so inventory and safe display use the
same metadata. Inventory can describe sensitive fields without reading rows.

Warnings
--------
Classification does not replace authorization or an explicit response
schema at an application boundary.
"""

from ..fields import CLASSIFICATIONS


def classifications(field):
    return tuple(marker.__name__ for marker, *rest in field.markers if marker in CLASSIFICATIONS)


def redact_fields(metadata):
    def transform(cls, attributes):
        return [
            field.evolve(repr=lambda value: "<redacted>")
            if field.repr and field.name in metadata and classifications(metadata[field.name])
            else field
            for field in attributes
        ]

    return transform
