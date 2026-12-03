from narabi import Increment, Primary, record, scope, table


@table(name="orders")
class Order:
    id: Primary[int] = Increment()
    customer_id: int
    total_cents: int

    @scope
    def for_customer(query, customer_id: int):
        return query.where(customer_id=customer_id)


@record
class OrderLine:
    customer_id: int
    total_cents: int


@table(name="customer_summaries")
class CustomerSummary:
    customer_id: Primary[int]
    orders: int
    total_cents: int
