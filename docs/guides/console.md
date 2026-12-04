Console
=======

[How-to guides](README.md)

Open an interactive session from your configured project.

~~~~ sh
uv add 'narabi-orm[console]'
narabi console
~~~~

`models()` lists the preloaded models. Use `await` to query them in the prompt.

~~~~ python
models()
await Book.where(title="Kindred").first()
~~~~

Exit with `exit()`.


Try a write and roll it back
----------------------------

~~~~ sh
narabi console --sandbox
~~~~

| When             | What happens                                           |
| ---------------- | ------------------------------------------------------ |
| A cell succeeds  | Its changes are visible to later cells in the session. |
| A cell fails     | Narabi rolls it back to its savepoint.                 |
| The session ends | Narabi rolls back the session's writes.                |

> [!TIP]
> Run database operations directly in the prompt task. The sandbox manages
> transaction boundaries for you.
