"""Inputs: The fixture has a Pen with quantity 7. The demo sets it to 10 in memory and
writes 12 directly to SQLite.

Output: The pending diff shows 7 and 10. After discarding and refreshing, the instance
reads 12.

Refresh reloads stored values, so save any local edits you want to retain first.
"""

from examples.features._support import Item, run_demo


async def demo(db):
    item = await Item.find_by(name="Pen", db=db)
    item.quantity = 10
    assert item.changed and item.changes == {"quantity": (7, 10)}
    item.discard_changes()
    assert not item.changed
    stored_quantity = 12
    await db.execute("UPDATE item SET quantity = ? WHERE id = ?", (stored_quantity, item.id))
    await item.refresh()
    assert item.quantity == stored_quantity and not item.changed
    print("Pending edit discarded. Refreshed quantity: 12.")


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
