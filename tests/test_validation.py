from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from narabi import (
    AutoIncrement,
    Length,
    Primary,
    Range,
    ValidationError,
    convert,
    normalize,
    record,
    table,
    validate,
)


@record
class Signup:
    age: Range[int, 18, 120]
    name: Length[str, 2, 40]
    tags: Length[list[str], 1, 5] | None = None

    @normalize("age")
    def limit_age(age):
        return min(age, 120)

    @convert("age")
    def parse(age):
        return int(age)

    @normalize("name")
    def trim(name):
        return name.strip()

    @validate("name", message="Name unavailable")
    async def available(self):
        return self.name != "Taken"

    @validate(message="Name cannot be numeric")
    def descriptive(self):
        return not self.name.isnumeric()


@table
class Member:
    name: Length[str, 2, 40]
    id: Primary[Range[int, 1, 100]] = AutoIncrement()

    @normalize("name")
    def trim(name):
        return name.strip()


class ValidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_validation_prepares_values_without_changing_inputs(self):
        signup = Signup("130", " Ada ", ["member"])
        self.assertTrue((await signup.validate()).valid)
        self.assertEqual((signup.age, signup.name), ("130", " Ada "))

    async def test_field_and_model_errors(self):
        result = await Signup("invalid", " x ", []).validate()
        self.assertFalse(result.valid)
        self.assertEqual(
            [(error.field, error.code) for error in result.errors],
            [("age", "convert"), ("name", "length"), ("tags", "length")],
        )
        self.assertEqual((await Signup("16", "Ada").validate()).errors[0].code, "range")
        error, = (await Signup("20", " Taken ").validate()).errors
        self.assertEqual((error.field, error.message), ("name", "Name unavailable"))
        error, = (await Signup("20", " 12 ").validate()).errors
        self.assertIsNone(error.field)

    async def test_table_validates_before_insert_and_update(self):
        class Database:
            placeholder = "?"
            execute = AsyncMock(return_value=[(1,)])

            def _on_rollback(self, callback):
                pass

        database = Database()
        member = Member("x")
        with self.assertRaises(ValidationError) as invalid:
            await member.save(db=database)
        self.assertEqual(invalid.exception.errors[0].field, "name")
        database.execute.assert_not_awaited()
        self.assertIsNone(member.id)

        member.name = " Ada "
        await member.save(db=database)
        self.assertEqual(database.execute.await_args.args[1], ("Ada",))
        self.assertEqual((member.name, member.id), ("Ada", 1))

        database.execute.reset_mock()
        member.name = " "
        with self.assertRaises(ValidationError):
            await member.save()
        database.execute.assert_not_awaited()
