from examples.features._support import Item, run_demo

from record import record


@record
class Draft:
    name: str
    quantity: int


async def demo(db):
    draft = Draft("Marker", 2)
    item = await Item.create(db=db, **draft.to_dict())
    await item.update(quantity=4)
    assert (await Item.require(item.id, db=db)).quantity == 4
    assert await item.delete()
    assert await Item.find(item.id, db=db) is None
    print("Created, updated, loaded, and deleted a table record.")


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
