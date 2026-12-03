"""Read a sales report and keep its stored totals in step with order writes."""

from asyncio import run
from pathlib import Path

from examples.features._support import cli, copy_project
from narabi import Database, it
from narabi.query import count, sum

from .models import CustomerSummary, Order, OrderLine


class CancelledOrder(Exception):
    pass


async def record_order(customer_id: int, total_cents: int):
    """Write an order and refresh the summary inside the caller's transaction."""
    await Order.create(customer_id=customer_id, total_cents=total_cents)
    orders = Order.for_customer(customer_id)
    await CustomerSummary.bulk_upsert(
        [{"customer_id": customer_id, "orders": await orders.count(),
          "total_cents": await orders.sum(it.total_cents)}],
        conflict="customer_id",
        update=("orders", "total_cents"),
    )


async def demo(db: Database):
    async with db.transaction():
        await record_order(42, 1200)
        await record_order(42, 800)
        await record_order(7, 500)

    try:
        async with db.transaction():
            await record_order(42, 999)
            pending = await CustomerSummary.require(42)
            assert (pending.orders, pending.total_cents) == (3, 2999)
            raise CancelledOrder()
    except CancelledOrder:
        pass

    lines = await Order.where(db=db).for_customer(42).select(OrderLine)
    grouped = await Order.where(db=db).group_by(it.customer_id).rows(
        customer_id=it.customer_id, orders=count(), total_cents=sum(it.total_cents),
    )
    committed = await CustomerSummary.require(42, db=db)
    assert lines == [OrderLine(42, 1200), OrderLine(42, 800)]
    assert grouped == [
        {"customer_id": 7, "orders": 1, "total_cents": 500},
        {"customer_id": 42, "orders": 2, "total_cents": 2000},
    ]
    assert (committed.orders, committed.total_cents) == (2, 2000)
    print(f"Order lines: {lines}")
    print(f"Grouped totals: {grouped}")
    print(f"Customer 42 after rollback: {committed.orders} orders, {committed.total_cents} cents")


if __name__ == "__main__":
    with copy_project(Path(__file__).parent) as root:
        cli(root, "migrate")
        run(demo(Database.from_config(root / "pyproject.toml")))
