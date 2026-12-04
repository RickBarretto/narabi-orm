"""Inputs: Two notes are created without arguments, and one gets a new tag.

Output: Their tag lists stay independent, their timestamps are UTC, and their generated
IDs are UUIDs.

Use Factory(list) when each instance needs a fresh mutable collection.
"""

from uuid import UUID

from narabi import record
from narabi.fields import UUID4, UUID7, Factory, Now


@record
class Note:
    tags: list[str] = Factory(list)
    created_at: object = Now()
    request_id: str = UUID4()
    id: str = UUID7()


UUID4_VERSION = 4
UUID7_VERSION = 7

first, second = Note(), Note()
first.tags.append("new")
assert second.tags == []
assert first.created_at.utcoffset().total_seconds() == 0
assert UUID(first.request_id).version == UUID4_VERSION
assert UUID(first.id).version == UUID7_VERSION
assert first.id != second.id
print("Independent defaults, UTC timestamps, and UUIDs verified.")
