"""Inputs: A cart contains one nested line for two pens.

Output: The script prints nested JSON and verifies the cart round-trips through
structured data.

A smaller record class makes a useful projection when callers need only selected fields.
"""

from narabi import record


@record
class Line:
    name: str
    quantity: int


@record
class Cart:
    lines: list[Line]


@record
class Label:
    name: str


cart = Cart([Line("Pen", 2)])
assert Cart.from_dict(cart.to_dict()) == cart
assert Label.from_record(cart.lines[0]) == Label("Pen")
print(cart.to_json())
