from examples.features._support import Item, run_demo
from record import it

async def demo(db):
    page = await Item.where(db=db).order_by(-it.quantity)[1:3]
    assert [item.name for item in page] == ["Pencil", "Notebook"]
    print([item.name for item in page])


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
