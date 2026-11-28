"""Inputs: An item query filters by quantity 7 and projects into Label, which declares only
name.

Output: The projected row is Label(name='Pen').

Use a projection to fetch just the fields a list or response actually needs.
"""

from examples.features._support import Item, run_demo

from record import record


@record
class Label:
    name: str


async def demo(db):
    # quantity participates in the filter even though Label only needs name.
    labels = await Item.where(quantity=7, db=db).select(Label)
    assert labels == [Label("Pen")]
    print(labels)


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
