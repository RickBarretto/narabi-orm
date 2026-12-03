Reports and synchronous projections
===================================

[How-to guides](README.md)

Use a scope to reuse a report filter, project just the fields the reader
needs, and calculate grouped totals in the database. If the application
also stores those totals, write them in the same transaction as the orders.

The [runnable example](../../examples/features/reports_and_projections/README.md)
uses two tables created by a migration.

| Table | Columns | Purpose |
| --- | --- | --- |
| `orders` | `id` (primary key), `customer_id`, `total_cents` | Store individual orders. |
| `customer_summaries` | `customer_id` (primary key), `orders`, `total_cents` | Store one count and total per customer. |

Read typed order lines
----------------------

Import `scope` from `narabi` and define this method on the `Order` table. A scope with a parameter
chains on the model or an existing relation.

~~~~ python
@scope
def for_customer(query, customer_id: int):
    return query.where(customer_id=customer_id)
~~~~

Use a standalone record to describe the columns a report needs. The record
has no table of its own. Its field names match the fields on `Order`.

~~~~ python
from narabi import record


@record
class OrderLine:
    customer_id: int
    total_cents: int


lines = await Order.for_customer(42).select(OrderLine)
~~~~

For customer 42, the example returns `OrderLine(42, 1200)` and
`OrderLine(42, 800)`. The report keeps money in integer cents.

Group totals by customer
------------------------

Use `rows()` for a grouped report. Each keyword becomes a key in the
returned dictionaries. Group by the customer ID and aggregate the other
values.

~~~~ python
from narabi import it
from narabi.query import count, sum

totals = await Order.all.group_by(it.customer_id).rows(
    customer_id=it.customer_id,
    orders=count(),
    total_cents=sum(it.total_cents),
)
~~~~

| Customer | Orders | Total in cents |
| --- | ---: | ---: |
| 7 | 1 | 500 |
| 42 | 2 | 2,000 |

Store the summary with the order
--------------------------------

Create the order first so the aggregate sees it. Then upsert the summary
using its customer ID as the conflict key. The two writes share the configured
database and the transaction. An exception leaving the block rolls back both.

~~~~ python
from narabi import Database, it

db = Database.from_config()
customer_id = 42

async with db.transaction():
    await Order.create(customer_id=customer_id, total_cents=1200)
    orders = Order.for_customer(customer_id)
    await CustomerSummary.bulk_upsert(
        [
            {
                "customer_id": customer_id,
                "orders": await orders.count(),
                "total_cents": await orders.sum(it.total_cents),
            },
        ],
        conflict="customer_id",
        update=("orders", "total_cents"),
    )
~~~~

The example also inserts a third order for customer 42 and recalculates the
summary. Inside the transaction, the summary shows three orders and 2,999
cents. After a deliberate exception, the third order is absent and the
summary is back to two orders and 2,000 cents.

This SQLite example inserts before recalculating, so it holds the writer
lock while computing the summary. On PostgreSQL, concurrent transactions
can both read totals that exclude an uncommitted order. If using this
pattern there, serialize writers per customer before recalculating, or
maintain the summary with an atomic increment.
