from record import Increment, Primary, table


@table
class Entry:
    id: Primary[int] = Increment()
    name: str
    note: str | None = None
