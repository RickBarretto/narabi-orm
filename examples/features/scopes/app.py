"""Inputs: The query combines in_stock with at_least(5) over three fixture items.

Output: Only Pen satisfies the resulting relation.

Parameterized scopes can be called on an existing relation and preserve filters already
applied.
"""

from examples.features._support import Item, run_demo


async def demo(db):
    matches = await Item.where(db=db).in_stock.at_least(5)
    assert [item.name for item in matches] == ["Pen"]
    print([item.name for item in matches])


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
