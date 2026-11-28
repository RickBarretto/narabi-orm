from examples.features._support import Item, run_demo
from record import it

async def demo(db):
    stocked = Item.where(it.quantity > 0, db=db)
    assert await stocked.count == 2
    assert await stocked.exists
    assert await stocked.sum(it.quantity) == 10
    assert await stocked.avg(it.quantity) == 5
    print("2 stocked items, 10 units total, 5 on average.")


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
