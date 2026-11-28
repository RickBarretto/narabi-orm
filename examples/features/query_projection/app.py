from examples.features._support import Item, run_demo

from record import record


@record
class Label:
    name: str


async def demo(db):
    labels = await Item.where(quantity=7, db=db).select(Label)
    assert labels == [Label("Pen")]
    print(labels)


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
