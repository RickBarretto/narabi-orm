"""Compute aggregates on the relation

SQLite can return a scalar without loading each record.
"""

from examples.features._support import Item, run_demo
from narabi import it


async def demo(db):
    """The shared fixture has three items with quantities 3, 0, and 7."""
    stocked_quantities = (3, 7)
    stocked = Item.where(it.quantity > 0, db=db)    # Items with quantity > 0

    assert await stocked.count == len(stocked_quantities)                 # (3, 7)
    assert await stocked.exists                     # True

    assert await stocked.sum(it.quantity) == sum(stocked_quantities)     # 3 + 7 = 10
    assert await stocked.avg(it.quantity) == sum(stocked_quantities) / len(stocked_quantities)      # (3 + 7) / 2 = 5

    print("2 stocked items, 10 units total, 5 on average.")


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
