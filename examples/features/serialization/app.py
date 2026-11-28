from record import record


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
