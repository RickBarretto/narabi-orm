"""Inputs: A new note has padded text, and a later assignment changes the text.

Output: The save hook trims the text, and the final event records the commit.

Use an after-commit hook when a side effect should happen only after the write commits.
"""

from examples.features._support import run_demo
from record import Increment, Primary, after, before, on, table

events = []


@table
class Note:
    id: Primary[int] = Increment()
    text: str

    @on.change("text")
    def changed(self):
        events.append("changed")

    @before.save
    def clean(self):
        self.text = self.text.strip()

    @after.commit
    def committed(self):
        events.append("committed")


async def demo(db):
    note = await Note.create(text="  first  ", db=db)
    assert note.text == "first"
    events.clear()
    note.text = "second"
    assert events == ["changed"]
    async with db.transaction():
        await note.save()
        assert "committed" not in events
    assert events[-1] == "committed"
    print(events)


if __name__ == "__main__":
    run_demo(demo, Note)
