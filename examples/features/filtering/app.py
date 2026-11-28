from examples.features._support import Item, run_demo
from record import it

async def demo(db):
    matches = await Item.where(it.name.contains("Pen") & (it.quantity > 3), db=db)
    assert [item.name for item in matches] == ["Pen"]
    print([item.name for item in matches])


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
