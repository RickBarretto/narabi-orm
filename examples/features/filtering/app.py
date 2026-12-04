"""Inputs: Pencil and Pen both contain 'Pen', but only Pen has quantity above 3.

Output: The result is ['Pen'].

Wrap comparison expressions in parentheses when combining them with & or |.
"""

from examples.features._support import Item, run_demo
from narabi.query import it


async def demo(db):
    minimum = 3
    matches = await Item.where(it.name.contains("Pen") & (it.quantity > minimum), db=db)
    assert [item.name for item in matches] == ["Pen"]
    print([item.name for item in matches])


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
