"""Inputs: The fixture contains stock levels of 7, 3, and 0.

Output: The slice returns Pencil and Notebook after skipping Pen.

Apply a stable ordering before slicing so pages are reproducible for the same data.
"""

from examples.features._support import Item, run_demo
from narabi.query import it


async def demo(db):
    page = await Item.where(db=db).order_by(-it.quantity)[1:3]
    assert [item.name for item in page] == ["Pencil", "Notebook"]
    print([item.name for item in page])


if __name__ == "__main__":
    run_demo(demo, Item, fixture='items')
