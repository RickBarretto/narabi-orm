Update matching rows in one statement
=====================================

[How-to guides](README.md)

Use a filtered relation to change rows without loading them into Python.
For example, claim a pending job and increment its attempt count atomically.

~~~~ python
from narabi import it

affected = await Job.where(id=7, status="pending").update(
    status="running",
    attempts=it.attempts + 1,
)
if affected == 1:
    print("Job claimed")
~~~~

The return value is the affected-row count. A zero means the filter matched
no rows. A relation without a filter raises before it sends any SQL.

~~~~ pycon
>>> await Job.where().update(status="paused")
Traceback (most recent call last):
    ...
ValueError: Relation.update() requires an explicit filter
~~~~

To deliberately update every visible row, supply a predicate that matches
every persisted primary key.

~~~~ python
await Job.where(it.id.is_not_null()).update(status="paused")
~~~~

Assignments accept literals, field copies, and expressions using `+`, `-`,
and `*`. Use a filtered table relation without joins, ordering, pagination,
grouping, or loading modifiers. Soft-deleted rows are hidden unless you
use `with_deleted`.

A relation update sets the managed `updated_at` value when present and relies
on database constraints. Use an instance's `update()` when you need model
validation or lifecycle hooks. Refresh already loaded instances to see the
changes.
