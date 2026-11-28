from narabi import Increment, Personal, Primary, table


@table
class Entry:
    id: Primary[int] = Increment()
    name: Personal[str]
