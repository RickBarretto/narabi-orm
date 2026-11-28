"""Inputs: A new note starts with text 'first' and is later edited.

Output: Both timestamps start equal. Only the update timestamp can advance on edit.

The values are timezone-aware UTC datetimes. Format them for the viewer at the
application boundary.
"""

from examples.features._support import run_demo
from narabi import Increment, Primary, table


@table.timestamps
class Note:
    id: Primary[int] = Increment()
    text: str


async def demo(db):
    note = await Note.create(text="first", db=db)
    created = note.created_at
    updated = note.updated_at
    assert created == updated
    await note.update(text="edited")
    assert note.created_at == created
    assert note.updated_at >= updated
    print(note.created_at, note.updated_at)


if __name__ == "__main__":
    run_demo(demo, Note)
