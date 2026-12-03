Console
=======

[How-to guides](README.md)

Install the `console` extra, then run `narabi console` from a configured
project. `models()` lists the preloaded models. Enter
`await Book.where(title="Kindred").first()` to query the database.

Run `narabi console --sandbox` to keep writes visible across cells and roll
them back when the session ends. A failed cell rolls back to its savepoint.
Run operations on the selected database in the prompt task and let the
console manage transaction boundaries. Use `exit()` when you are done.
