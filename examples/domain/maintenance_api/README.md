# Maintenance ticket API

A FastAPI service for facilities maintenance. Create a ticket, list open
tickets, resolve a reported issue, or archive and restore tickets. Narabi
validates and persists records in SQLite. FastAPI serves the HTTP API and
interactive docs. The `@after.commit` hook logs the ticket's new status
after each successful write.

Run from this directory with Python 3.12+ and uv.

```sh
uv sync --project ../../.. --no-install-project --extra sqlite --group examples
PYTHONPATH=../../.. uv run --project ../../.. --no-sync python -m uvicorn app:app
```

Open [the API docs](http://127.0.0.1:8000/docs), or try the workflow from
another terminal.

```sh
curl -X POST http://127.0.0.1:8000/tickets \
  -H 'Content-Type: application/json' \
  -d '{"title":"Replace the hallway light","reporter":"reporter@example.com"}'
curl http://127.0.0.1:8000/tickets
curl -X PATCH http://127.0.0.1:8000/tickets/1/resolve
curl -X DELETE http://127.0.0.1:8000/tickets/1
curl -X PATCH http://127.0.0.1:8000/tickets/1/restore
```

Use the ID returned by the create request. Archiving hides a ticket from
ordinary reads and keeps it in SQLite. Restoring makes it readable again and
preserves its resolution status. The app creates `maintenance.sqlite3` in the working directory. Set
`TICKETS_DATABASE` to use a different file.

The optional reporter is stored with the ticket and marked `Personal[str]`.
The public response projection returns only the ticket ID, title, and
resolution status. The debug log uses the redacted ticket representation.

Define this shell function in the example directory to run the CLI from source.

```sh
narabi() {
  uv sync --project ../../.. --no-install-project --extra sqlite --group examples &&
    PYTHONPATH=../../.. uv run --project ../../.. --no-sync python -m record "$@"
}
```

```sh
narabi privacy inventory
narabi doctor
```

The inventory includes `app.Ticket.reporter`. Doctor reports connectivity
without printing ticket data or SQL parameters.

To print a sample create, list, and resolve workflow without starting a
server, run this from the repository root:

```sh
uv sync --no-install-project --extra sqlite --group examples
uv run --no-sync python -m examples.domain.maintenance_api.demo
```
