"""Inputs: A Draft supplies a name and quantity without a database ID.

Output: The demo creates a row, loads the updated quantity, then verifies deletion.

Increment() lets the database assign the primary key when the row is inserted.
"""

from examples.features._support import Item, run_demo
from narabi import record


@record
class Draft:
    name: str
    quantity: int


async def demo(db):
    draft = Draft("Marker", 2)
    item = await Item.create(db=db, **draft.to_dict())
    new_quantity = 4
    await item.update(quantity=new_quantity)
    assert (await Item.require(item.id, db=db)).quantity == new_quantity
    assert await item.delete()
    assert await Item.find(item.id, db=db) is None
    print("Created, updated, loaded, and deleted a table record.")


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
