"""Inputs: Names contain extra spaces, and quantities arrive as strings.

Output: The valid order passes. The invalid one reports a reserved name and an out-of-
range quantity.

Use normalize for canonical forms and convert for changes of type.
"""

import asyncio

from record import Length, Range, convert, normalize, record, validate


@record
class Order:
    name: Length[str, 2, 30]
    quantity: Range[int, 1, 10]

    @normalize("name")
    def trim(value):
        return value.strip()

    @convert("quantity")
    def parse(value):
        return int(value)

    @validate("name", message="This name is reserved")
    def available(self):
        return self.name != "reserved"


async def main():
    assert (await Order("  pen  ", "2").validate()).valid
    result = await Order(" reserved ", "20").validate()
    assert {error.field for error in result.errors} == {"name", "quantity"}
    print(result.errors)


asyncio.run(main())
