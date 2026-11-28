# Maintenance ticket API

A FastAPI service for facilities maintenance. Create a ticket, list open
tickets, or resolve a reported issue. Actum validates and persists records
in SQLite. FastAPI serves the HTTP API and interactive docs.

Run from this directory with Python 3.12+ and uv.

```sh
uv run uvicorn app:app
```

Open [the API docs](http://127.0.0.1:8000/docs), or try the workflow from
another terminal.

```sh
curl -X POST http://127.0.0.1:8000/tickets \
  -H 'Content-Type: application/json' \
  -d '{"title":"Replace the hallway light"}'
curl http://127.0.0.1:8000/tickets
curl -X PATCH http://127.0.0.1:8000/tickets/1/resolve
```

Use the ID returned by the create request when resolving a ticket. The app
creates `maintenance.sqlite3` in the working directory. Set
`TICKETS_DATABASE` to use a different file.
