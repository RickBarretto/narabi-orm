"""Validate and serialize an imported order without a database.

Inputs: Two supplier payloads. Quantities arrive as strings, and one line has quantity
zero.

Output: Accepted order JSON, the rejected quantity, and the changed review flag after an
edit.

The private integration token is a demo value. Keep real credentials out of sample
payloads.
"""

import asyncio
from datetime import datetime

from narabi import (
    UUID4,
    Factory,
    Length,
    Now,
    Personal,
    Private,
    Range,
    on,
    record,
    validate,
)


@record
class LineItem:
    sku: Length[str, 3, 24]
    quantity: Range[int, 1, 100]
    unit_price_cents: Range[int, 0, 1_000_000]


@record
class SupplierContact:
    email: Personal[str]
    integration_token: Private[str]


@record
class Order:
    customer: Length[str, 2, 100]
    items: list[LineItem]
    id: str = UUID4()
    imported_at: datetime = Now()
    notes: list[str] = Factory(list)
    reviewed: bool = False

    @on.change("items")
    def require_review(self):
        self.reviewed = False

    @validate("items", message="An order must have at least one item")
    def has_items(self):
        return bool(self.items)

    @property
    def total_cents(self):
        return sum(item.quantity * item.unit_price_cents for item in self.items)


async def main():
    contact = SupplierContact("buyer@example.com", "demo-token")
    print(contact)
    print(contact.to_json())

    incoming = [
        {
            "customer": "Ada Lovelace",
            "items": [
                {"sku": "NOTEBOOK", "quantity": "2", "unit_price_cents": 1250},
                {"sku": "PENCIL", "quantity": "3", "unit_price_cents": 150},
            ],
        },
        {
            "customer": "Grace Hopper",
            "items": [{"sku": "PENCIL", "quantity": "0", "unit_price_cents": 150}],
        },
    ]

    for payload in incoming:
        order = Order.from_dict(payload)
        checks = [("order", await order.validate())]
        for number, item in enumerate(order.items, start=1):
            checks.append((f"item {number}", await item.validate()))
        errors = [
            f"{label} {error.field}: {error.message}"
            for label, result in checks
            for error in result.errors
        ]
        if errors:
            print(f"Rejected order for {order.customer}")
            for error in errors:
                print(f"  {error}")
            continue
        order.reviewed = True
        print(f"Accepted order for {order.customer}, total {order.total_cents} cents")
        print(order.to_json())

        first, *remaining = order.items
        corrected = LineItem(first.sku, first.quantity + 1, first.unit_price_cents)
        order.items = [corrected, *remaining]
        print(f"Supplier quantity correction for {order.customer}, review required: {not order.reviewed}")


if __name__ == "__main__":
    asyncio.run(main())
