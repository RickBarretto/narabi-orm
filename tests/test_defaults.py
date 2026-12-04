from __future__ import annotations

import unittest
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import RFC_4122, UUID

from narabi import (
    UUID4,
    UUID7,
    AutoIncrement,
    Factory,
    Increment,
    Now,
    Primary,
    record,
    table,
)


@record
class Event:
    tags: list[str] = Factory(list)
    created_at: datetime = Now()
    label: str
    optional: list[str] | None = Factory(list)


@table
class Entry:
    id: Primary[str] = UUID4()
    ordered_id: str = UUID7()
    label: str


class DefaultsTests(unittest.TestCase):
    def test_factories_run_per_instance_and_accept_explicit_values(self):
        first = Event("first")
        second = Event("second")
        first.tags.append("one")
        self.assertEqual(second.tags, [])
        self.assertIs(first.created_at.tzinfo, UTC)

        timestamp = datetime(2026, 1, 1, tzinfo=UTC)
        event = Event.from_dict({
            "label": "explicit", "created_at": timestamp.isoformat(), "optional": None,
        })
        self.assertEqual((event.created_at, event.tags, event.optional), (timestamp, [], None))

    def test_uuid_defaults_have_expected_versions_and_timestamp(self):
        milliseconds = 1_800_000_000_000
        with patch("narabi.core.fields.defaults.time_ns", return_value=milliseconds * 1_000_000):
            first = Entry("first")
            second = Entry.from_dict({"label": "second"})

        self.assertEqual(UUID(first.id).version, 4)
        ordered = UUID(first.ordered_id)
        self.assertEqual(ordered.version, 7)
        self.assertEqual(ordered.variant, RFC_4122)
        self.assertEqual(ordered.int >> 80, milliseconds)
        self.assertNotEqual(first.id, second.id)
        self.assertNotEqual(first.ordered_id, second.ordered_id)
        self.assertEqual(Entry.from_dict(first.to_dict()), first)
        self.assertEqual(Entry("first", id=first.id, ordered_id=first.ordered_id), first)

    def test_increment_preserves_the_legacy_marker(self):
        self.assertIs(AutoIncrement, Increment)
