Why Narabi exists
=================

I wanted a Python ORM I would reach for before writing SQL by hand.

With SQLAlchemy, I often found that writing the SQL directly felt easier than
setting up the objects around it. I had the same experience with migration
tools such as Alembic andkv Aerich. For the projects I was working on, the
amount of code between the task and the result was more than I wanted to
maintain. SQLModel's typed models appealed to me, but when I tried to use them
asynchronously, the examples I needed were hard to find. These projects make
different tradeoffs, and many applications benefit from them.

Rails Active Record gave me a model for what I wanted. Start with a book. Ask
the book model for its rows. Save a change through the book you already have.
Use a transaction when an operation needs one. Narabi brings that workflow to
ordinary Python classes with type annotations and explicit `await`.


Make the common path short
--------------------------

A reader looking up a book should be able to follow the query without first
learning how the application assembled its persistence layer. A developer
reviewing a schema change should be able to read the generated migration,
inspect the SQL, and see which changes require extra care. Narabi puts those
operations in the same library so there is one workflow to learn.

Short code is valuable when each line does something you can name. Narabi uses
conventions for choices such as table naming when a project opts in. It keeps
transaction boundaries and schema changes visible. When SQL expresses an idea
more directly, use `Database.execute()` with bound parameters.


Make sensitive fields visible in the model
------------------------------------------

The maintainer reading a customer model should be able to see which fields are
personal, sensitive, or private. Narabi uses that classification to redact
record representations, omit private fields from default serialization, and
show an inventory of classified fields. The declaration sits beside the field
it describes, where someone reviewing a change can see it.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

Start with the [bookstore tutorial](docs/tutorial.md) or see
[how the same workflow looks in other libraries](docs/comparisons.md).
