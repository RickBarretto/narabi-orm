from __future__ import annotations

import unittest

from narabi import Length, Primary, Unique, record, table
from narabi.fields import Field, describe


class RecordTests(unittest.TestCase):
    def test_record_constructs_data_without_a_database(self):
        class Summary:
            name: Length[str, 1, 120]
            active: bool = True

        self.assertIs(record(Summary), Summary)
        summary = Summary("Ada")
        self.assertEqual((summary.name, summary.active), ("Ada", True))
        self.assertFalse(hasattr(summary, "save"))

    def test_nested_and_nullable_metadata(self):
        self.assertEqual(
            describe(Unique[Length[str, 1, 120]] | None),
            Field(str, ((Unique,), (Length, 1, 120)), nullable=True),
        )

    def test_table_and_legacy_record_recognize_primary_fields(self):
        @table(name="accounts")
        class Account:
            id: Unique[Primary[int]]

        @record(table="legacy_accounts")
        class LegacyAccount:
            id: Primary[int]

        @record
        class LegacyEntry:
            id: Primary[int]

        self.assertEqual(Account._record_key, "id")
        self.assertEqual(Account._record_table_name, "accounts")
        self.assertEqual(LegacyAccount._record_table_name, "legacy_accounts")
        for model in (Account, LegacyAccount, LegacyEntry):
            self.assertTrue(callable(model(1).save))

    def test_table_requires_primary_field(self):
        with self.assertRaisesRegex(TypeError, "needs exactly one Primary field"):
            @table
            class MissingKey:
                name: str
