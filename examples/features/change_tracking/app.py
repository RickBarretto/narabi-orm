from examples.features._support import Item, run_demo


async def demo(db):
    item = await Item.find_by(name="Pen", db=db)
    item.quantity = 10
    assert item.changed and item.changes == {"quantity": (7, 10)}
    item.discard_changes()
    assert not item.changed
    await db.execute("UPDATE item SET quantity = ? WHERE id = ?", (12, item.id))
    await item.refresh()
    assert item.quantity == 12 and not item.changed
    print("Pending edit discarded. Refreshed quantity: 12.")


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
