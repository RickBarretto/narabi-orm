from __future__ import annotations

from typing import Annotated

from .prototype import Primary, Ref, Relation, Unique, has_many, table


@table.timestamps
class Author:
    id: Annotated[str, Primary]
    email: Annotated[str, Unique]

    @has_many
    def books(self) -> Relation[Book]: ...


@table
class Book:
    id: Annotated[str, Primary]
    author: Ref[Author]
    title: str
    published: bool = False
