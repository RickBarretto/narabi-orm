Store enums with stable IDs
===========================

[How-to guides](README.md)

Declare an enum with `@table` and use its type on a model field.

~~~~ python
from enum import IntEnum

from narabi import Increment, Primary, table


@table(name="statuses")
class Status(IntEnum):
    DRAFT = 1
    PUBLISHED = 2


@table(name="articles")
class Article:
    id: Primary[int] = Increment()
    status: Status = Status.DRAFT
~~~~

Generate and review a migration, then apply it.

~~~~ sh
narabi migration create add_articles
narabi migrate
~~~~

All fields using `Status` share the lookup table. The migration records the
initial IDs. The article stores `status_id`, an indexed foreign key.

| Lookup ID | Member name | Python value |
| --------: | ----------- | -----------: |
|         0 | `DRAFT`     |            1 |
|         1 | `PUBLISHED` |            2 |

`StrEnum` stores its string value. Plain `Enum` stores its member name.
Use `Status | None` for a nullable field.

~~~~ python
draft = await Article.create()
published = await Article.where(status=Status.PUBLISHED)
assert draft.status is Status.DRAFT
~~~~


Reorder or change values
------------------------

> [!IMPORTANT]
> Reordering members with explicit values is safe. Reordering members that
> use `auto()` can change their assigned numbers. Narabi checks both name
> and value and raises `EnumMappingError` if the live lookup disagrees.

To change the number that Python exposes, keep the ID and edit the lookup
in a migration. For example, migrate draft from `1` to `10`.

~~~~ python
from narabi import migrate


@migrate
async def renumber_draft(query):
    async with query.table("statuses") as table:
        table.enum_values({0: ("DRAFT", 10), 1: ("PUBLISHED", 2)})
~~~~

Update the enum declaration to match the migration. Existing draft articles
still store `0`. If two members claim the same number, the migration fails
before applying any change. A deliberate swap with unique final values
commits atomically. Coordinate deployments when the numbers are part of an
external contract.


Convert an existing scalar column
---------------------------------

The [runnable backfill example]
shows the complete migration against a temporary database.

Create and seed the lookup. Add a nullable `status_id` alongside the old
`status` column, with a reference to `statuses.id`. Then add a historical
transform to map the old values:

~~~~ python
from narabi import transform


@transform
async def backfill_status(query):
    for status in await query.statuses:
        await query.articles.where(status=status["value"]).update(status_id=status["id"])
    if await query.articles.where(status_id=None).exists:
        raise ValueError("Unmapped article status")
~~~~

Each lookup row updates all matching articles. If any article still has a
null ID, the migration rolls back.

After verification, make the new column required, apply its default and
index, and remove the old column in the reviewed migration. Use the same
staging pattern when switching a field to a different enum. Match by
meaning, since an ID can represent a different member in the other table.

Allocate fresh IDs for new members. Migrate referencing records before
removing a member so its retired ID can never acquire a new meaning.

[runnable backfill example]: https://github.com/RickBarretto/narabi-orm/blob/main/examples/features/persistent_enums/README.md
