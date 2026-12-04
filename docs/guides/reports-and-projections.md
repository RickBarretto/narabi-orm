Reports and synchronous projections
===================================

[How-to guides](README.md)

Read order lines for one customer, group sales totals in SQL, and update
the stored summary alongside each order.

The [runnable SQLite example]
creates both tables with a migration.

| Table                | Key           | Data                                 |
| -------------------- | ------------- | ------------------------------------ |
| `orders`             | `id`          | Customer ID and order total in cents |
| `customer_summaries` | `customer_id` | Order count and total in cents       |

[runnable SQLite example]: https://github.com/RickBarretto/narabi-orm/blob/main/examples/features/reports_and_projections/README.md


Read typed order lines
----------------------

Add this method to the `Order` model with `scope` imported from `narabi`.

~~~~ python
@scope
def for_customer(query, customer_id: int):
    return query.where(customer_id=customer_id)
~~~~

Define the columns the report needs in an ordinary `@record`. Narabi
selects the matching fields from the table.

~~~~ python
from narabi import record


@record
class OrderLine:
    customer_id: int
    total_cents: int


lines = await Order.for_customer(42).select(OrderLine)
~~~~

The example returns two typed order lines for customer 42, worth 1,200 and
800 cents.


Group totals by customer
------------------------

Use `rows()` for a grouped result. Its keyword arguments name the keys in
each returned dictionary.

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
| -------- | -----: | -------------: |
| 7        |      1 |            500 |
| 42       |      2 |          2,000 |


Store the summary with the order
--------------------------------

Insert the order before computing the totals so the aggregate includes it.
Use the summary table's customer ID as the upsert key.

~~~~ python
from narabi import Database, it

db = Database.from_config()
customer_id = 42

async with db.transaction():
    await Order.create(customer_id=customer_id, total_cents=1200)
    orders = Order.for_customer(customer_id)
    await CustomerSummary.bulk_upsert(
        [{
            "customer_id": customer_id,
            "orders": await orders.count(),
            "total_cents": await orders.sum(it.total_cents),
        }],
        conflict="customer_id",
        update=("orders", "total_cents"),
    )
~~~~

~~~~ mermaid
flowchart TD
    A["Insert order"] --> B["Recalculate customer totals"]
    B --> C["Upsert summary"]
    C --> D{"How does the transaction block exit?"}
    D -->|Completes| E["Commit both writes"]
    D -->|Exception| F["Roll back both writes"]
~~~~

The demo tries a third order for customer 42 and aborts after updating
the summary. After rollback, the order is absent and the stored summary is
back to **two orders and 2,000 cents**.

> [!IMPORTANT]
> In SQLite, inserting first takes the writer lock before recalculation.
> Concurrent PostgreSQL writers can compute totals without seeing each other's
> uncommitted orders. Serialize writes per customer before recalculating, or
> maintain the summary with an atomic increment.
