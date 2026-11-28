from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone

from narabi import AutoIncrement, Length, Primary, record, table


@record
class Address:
    city: Length[str, 1, 80]


@record
class AccountSummary:
    name: str
    addresses: list[Address]
    backup: Address | None = None
    active: bool = True


@table
class Account:
    name: str
    addresses: list[Address]
    created: datetime
    id: Primary[int] = AutoIncrement()


class SerializationTests(unittest.TestCase):
    def test_nested_records_round_trip(self):
        summary = AccountSummary("Ada", [Address("London")], Address("Paris"))
        data = {
            "name": "Ada",
            "addresses": [{"city": "London"}],
            "backup": {"city": "Paris"},
            "active": True,
        }
        self.assertEqual(summary.to_dict(), data)
        self.assertEqual(json.loads(summary.to_json()), data)
        self.assertEqual(AccountSummary.from_dict(data), summary)

    def test_project_table_fields_and_apply_defaults(self):
        account = Account("Ada", [Address("London")], datetime(2026, 11, 27, tzinfo=timezone.utc))
        account._record_state = (object(), 1)
        data = account.to_dict()
        self.assertEqual(set(data), {"name", "addresses", "created", "id"})
        self.assertEqual(Account.from_dict(data), account)
        summary = AccountSummary.from_record(account)
        self.assertEqual(summary, AccountSummary("Ada", [Address("London")]))
        self.assertIsNot(summary.addresses[0], account.addresses[0])

    def test_invalid_input_reports_the_field(self):
        with self.assertRaisesRegex(TypeError, "expects a mapping"):
            AccountSummary.from_dict([])
        with self.assertRaisesRegex(ValueError, "Unexpected fields"):
            AccountSummary.from_dict({"_record_state": None})
        with self.assertRaisesRegex(ValueError, "Missing field AccountSummary.name"):
            AccountSummary.from_dict({})
        with self.assertRaisesRegex(ValueError, "Invalid field AccountSummary.name"):
            AccountSummary.from_dict({"name": None, "addresses": []})
        with self.assertRaisesRegex(ValueError, "Invalid field AccountSummary.addresses"):
            AccountSummary.from_dict({"name": "Ada", "addresses": [{}]})
