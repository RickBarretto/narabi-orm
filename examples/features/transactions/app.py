"""Inputs: Ruler is inserted in a normal transaction. Eraser is inserted before a
deliberate exception.

Output: Ruler remains in SQLite, and Eraser is absent.

Let an error escape the transaction block to trigger rollback.
"""

from examples.features._support import Item, run_demo


class Cancelled(Exception):
    pass


async def demo(db):
    async with db.transaction():
        await Item.create(name="Ruler", quantity=2)
    try:
        async with db.transaction():
            await Item.create(name="Eraser", quantity=3)
            raise Cancelled()
    except Cancelled:
        pass
    assert await Item.find_by(name="Ruler", db=db) is not None
    assert await Item.find_by(name="Eraser", db=db) is None
    print("Ruler committed. Eraser rolled back.")


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
