import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database, Length, Personal, Private, Sensitive, record


@record
class Contact:
    email: Personal[Length[str, 1, 100]]
    secret: Sensitive[Private[str]]


@record
class Envelope:
    contacts: list[Contact]


class PrivacyTests(unittest.IsolatedAsyncioTestCase):
    async def test_classification_composes_with_validation_and_nested_serialization(self):
        contact = Contact("buyer@example.com", "secret-token")
        envelope = Envelope([contact])
        self.assertTrue((await contact.validate()).valid)
        self.assertFalse((await Contact("", "secret-token").validate()).valid)
        self.assertNotIn(contact.email, repr(envelope))
        self.assertNotIn(contact.secret, repr(envelope))
        self.assertEqual(json.loads(envelope.to_json()), {"contacts": [{"email": contact.email}]})
        self.assertEqual(Envelope.from_dict(envelope.to_dict(include_private=True)), envelope)
        self.assertEqual(Envelope.from_record(envelope), envelope)
        self.assertNotIn("secret", envelope.to_dict()["contacts"][0])

    async def test_sqlite_debug_messages_mask_bound_parameters(self):
        with TemporaryDirectory() as directory:
            db = Database("sqlite", Path(directory) / "test.sqlite3")
            with self.assertLogs("aiosqlite", level="DEBUG") as log:
                self.assertEqual(
                    await db.execute("SELECT ?", ("secret-positional",), fetch=True),
                    [("secret-positional",)],
                )
                self.assertEqual(
                    await db.execute("SELECT :value", {"value": "secret-named"}, fetch=True),
                    [("secret-named",)],
                )
            messages = "\n".join(log.output)
            self.assertIn("<redacted SQL parameters>", messages)
            self.assertNotIn("secret-positional", messages)
            self.assertNotIn("secret-named", messages)
