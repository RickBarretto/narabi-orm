Update matching rows in one statement
=====================================

[How-to guides](README.md)

Use a filtered relation to update rows without loading them. This example
claims a pending job and increments its attempt count in the same statement.

~~~~ python
from narabi import it

affected = await Job.where(id=7, status="pending").update(
    status="running",
    attempts=it.attempts + 1,
)
~~~~

`1` means the job was claimed. `0` means no row matched, for example
because another worker already claimed it.


A filter is required
--------------------

`update()` raises before sending SQL when the relation has no filter.

~~~~ pycon
>>> await Job.where().update(status="paused")
Traceback (most recent call last):
    ...
ValueError: Relation.update() requires an explicit filter
~~~~

To update every visible row deliberately, match every persisted primary key.

~~~~ python
await Job.where(it.id.is_not_null()).update(status="paused")
~~~~


Update behavior
---------------

 -  **Assignments** accept literals, field copies, and expressions with `+`,
    `-`, or `*`.
 -  **Scope** is a filtered table relation. Joins, ordering, pagination,
    grouping, and loading modifiers are unsupported.
 -  **Soft deletes** are hidden by default. Use `with_deleted` to include them.
 -  **Timestamps** use one managed `updated_at` value for the statement when
    the model has that field.

> [!NOTE]
> Set-based updates rely on database constraints. Use instance `update()`
> for model validation or lifecycle hooks. Refresh loaded instances to see
> the new values.
