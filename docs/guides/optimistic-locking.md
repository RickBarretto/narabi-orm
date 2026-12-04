Prevent stale writes with optimistic locking
============================================

[How-to guides](README.md)

Opt a table in when a write should fail if another caller changed the row
after you loaded it.

~~~~ python
from narabi import Primary, table


@table(name="articles", optimistic_lock=True)
class Article:
    id: Primary[int]
    title: str
~~~~

Narabi manages a `version` field. New rows start at `1`. Each guarded update
matches the primary key and loaded version, then increments the version
in the same statement.


Migrate an existing table
-------------------------

Generate the migration after opting in, then review and apply it.

~~~~ sh
narabi migration create add_article_version
narabi migrate --dry-run
narabi migrate
~~~~

The generated step adds `version INTEGER NOT NULL DEFAULT 1` using
`table.add("version", int, default=1)`. The default also initializes
existing rows. For a reversal, add an explicit rollback step to the migration.

~~~~ python
from narabi import rollback


@rollback
async def remove_article_version(query):
    async with query.table("articles") as article:
        article.remove("version")
~~~~

> [!WARNING]
> Remove the model opt-in when rolling back the column. The rollback
> requires `--allow-destructive` because it discards version numbers.


Handle a conflict
-----------------

Load the same article twice and save one edit before the other.

~~~~ python
first = await Article.require(1)
second = await Article.require(1)

await first.update(title="First edit")
await second.update(title="Second edit")
~~~~

~~~~ text
narabi.models.optimistic.StaleRecordError: Article changed or was deleted since it was loaded
~~~~

After a conflict, the losing instance still holds its pending edit. Save
the edit you want to keep before refreshing, then decide whether it should
still be applied. Refresh raises `LookupError` if the row is gone.

~~~~ python
pending_title = second.title
await second.refresh()
# Reapply only after reviewing the current row.
await second.update(title=pending_title)
~~~~


Which writes use the version?
-----------------------------

| Write                          | Version behavior                                                                                      |
| ------------------------------ | ----------------------------------------------------------------------------------------------------- |
| Instance save or update        | Compares the loaded version. A no-op save checks it without incrementing when it sends no SQL update. |
| Soft delete or restore         | Compares the loaded version and increments it when deletion state changes.                            |
| Hard delete                    | Compares the loaded version before deleting the row.                                                  |
| Relation update or bulk upsert | Increments the version on rows it updates.                                                            |
| Insert or bulk insert          | Uses the database default of `1`.                                                                     |

> [!IMPORTANT]
> When writing with raw SQL or another application, increment the version
> in the same statement so Narabi can detect the change.
