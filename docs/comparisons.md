Compare persistence workflows
=============================

[Back](flask.md) · [Summary](README.md) · [Next](architecture.md)

A bookstore needs to insert a book, find it, and place related writes in one
transaction. Each library below can do that. The examples use a migrated
table and an already configured database or session factory.


Narabi
------

This example uses a scaffolded project, where Narabi infers `books` from `Book`.

~~~~ python
from narabi import Increment, Primary, table

@table
class Book:
    id: Primary[int] = Increment()
    title: str

async with db.transaction():
    await Book.create(title="Kindred")
    book = await Book.where(title="Kindred").first()
~~~~

Narabi puts persistence and queries on typed Python models. `Database`
owns the connection and transaction. This fits applications that want an
async Active Record workflow with built-in migration and privacy tools.


Rails Active Record
-------------------

~~~~ ruby
class Book < ApplicationRecord
end

Book.transaction do
  Book.create!(title: "Kindred")
  book = Book.find_by(title: "Kindred")
end
~~~~

Rails Active Record draws the model attributes from the schema and uses
Rails conventions to connect classes, tables, and associations. It fits a
Ruby application that wants those conventions throughout the framework.
[Active Record Basics] · [Active Record Transactions]

[Active Record Basics]: https://guides.rubyonrails.org/active_record_basics.html
[Active Record Transactions]: https://api.rubyonrails.org/classes/ActiveRecord/Transactions/ClassMethods.html


SQLModel
--------

~~~~ python
from sqlmodel import Field, Session, SQLModel, select

class Book(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str

with Session(engine) as session, session.begin():
    session.add(Book(title="Kindred"))
    book = session.exec(select(Book).where(Book.title == "Kindred")).first()
~~~~

This example uses SQLModel's synchronous session API. SQLModel brings
Pydantic and SQLAlchemy together in typed models and fits applications
that want to share that ecosystem's persistence and validation patterns.
A session owns the transaction. [SQLModel documentation]

[SQLModel documentation]: https://sqlmodel.tiangolo.com/


SQLAlchemy ORM
--------------

~~~~ python
from sqlalchemy import select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class Book(Base):
    __tablename__ = "books"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str]

with SessionFactory.begin() as session:
    session.add(Book(title="Kindred"))
    book = session.scalars(select(Book).where(Book.title == "Kindred")).first()
~~~~

Here `SessionFactory` is a configured `sessionmaker`. The session tracks
objects and decides when to flush changes. SQLAlchemy fits projects that
want flexible mappings, explicit SQL expression composition, and control
over unit-of-work behavior. It provides a separate async session API.
[Session Basics] · [Async ORM]

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](flask.md) · [Summary](README.md) · [Next](architecture.md)

[Session Basics]: https://docs.sqlalchemy.org/en/20/orm/session_basics.html
[Async ORM]: https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
