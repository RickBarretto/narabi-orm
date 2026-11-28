from __future__ import annotations


from .prototype import Primary, Ref, Relation, Unique, has_many, table


@table.timestamps
class Author:
    id: Primary[str]
    email: Unique[str]

    @has_many
    def books(self) -> Relation[Book]: ...


@table
class Book:
    id: Primary[str]
    author: Ref[Author]
    title: str
    published: bool = False
