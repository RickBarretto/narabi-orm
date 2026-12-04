"""Track facilities maintenance tickets with FastAPI and Narabi."""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

from narabi import (
    Database,
    Increment,
    Length,
    Personal,
    Primary,
    ValidationError,
    after,
    normalize,
    table,
)

logger = logging.getLogger("uvicorn.error")


@table.soft_delete(name="tickets")
class Ticket:
    id: Primary[int] = Increment()
    title: Length[str, 3, 120]
    resolved: bool = False
    reporter: Personal[str] | None = None

    @normalize("title")
    def trim(title):
        return title.strip()

    @after.commit
    def log_status(self):
        if self.deleted_at is not None:
            status = "archived"
        else:
            status = "resolved" if self.resolved else "open"
        logger.info("Ticket %s committed (%s)", self.id, status)
        logger.debug("Committed ticket: %r", self)


class TicketRequest(BaseModel):
    title: str
    reporter: str | None = None


# Keep the public response independent of the request and database models.
class TicketResponse(BaseModel):
    title: str
    id: int
    resolved: bool

    @classmethod
    def from_ticket(cls, ticket: Ticket):
        return cls(id=ticket.id, title=ticket.title, resolved=ticket.resolved)


async def _prepare_ticket_schema(database: Database):
    async with database.transaction():
        await database.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                resolved BOOLEAN NOT NULL,
                deleted_at TEXT,
                reporter TEXT
            )
            """
        )
        columns = await database.execute("PRAGMA table_info(tickets)", fetch=True)
        names = {column[1] for column in columns}
        if "reporter" not in names:
            await database.execute("ALTER TABLE tickets ADD COLUMN reporter TEXT")
        if "deleted_at" not in names:
            await database.execute("ALTER TABLE tickets ADD COLUMN deleted_at TEXT")


async def _get_ticket(database: Database, ticket_id: int, *, include_archived=False):
    tickets = Ticket.where(db=database, id=ticket_id)
    if include_archived:
        tickets = tickets.with_deleted
    ticket = await tickets.first()
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket

def create_app(path: Path) -> FastAPI:
    database = Database("sqlite", path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await _prepare_ticket_schema(database)
        yield

    app = FastAPI(title="Facilities Maintenance", lifespan=lifespan)

    _register_ticket_reads(app, database)
    _register_ticket_changes(app, database)
    return app


def _register_ticket_reads(app, database):
    @app.post("/tickets", status_code=201)
    async def create_ticket(request: TicketRequest) -> TicketResponse:
        try:
            ticket = await Ticket.create(title=request.title, reporter=request.reporter, db=database)
        except ValidationError as error:
            raise HTTPException(
                status_code=422,
                detail=[{"field": item.field, "message": item.message} for item in error.errors],
            ) from error
        return TicketResponse.from_ticket(ticket)

    @app.get("/tickets")
    async def list_open_tickets() -> list[TicketResponse]:
        tickets = await Ticket.where(db=database, resolved=False)
        return [TicketResponse.from_ticket(ticket) for ticket in tickets]

    @app.get("/tickets/{ticket_id}")
    async def find_ticket(ticket_id: int) -> TicketResponse:
        ticket = await _get_ticket(database, ticket_id)
        return TicketResponse.from_ticket(ticket)


def _register_ticket_changes(app, database):
    @app.patch("/tickets/{ticket_id}/resolve")
    async def resolve_ticket(ticket_id: int) -> TicketResponse:
        ticket = await _get_ticket(database, ticket_id)
        await ticket.update(resolved=True)
        return TicketResponse.from_ticket(ticket)

    @app.delete("/tickets/{ticket_id}", status_code=204)
    async def archive_ticket(ticket_id: int) -> Response:
        ticket = await _get_ticket(database, ticket_id)
        if not await ticket.delete():
            raise HTTPException(status_code=404, detail="Ticket not found")
        return Response(status_code=204)

    @app.patch("/tickets/{ticket_id}/restore")
    async def restore_ticket(ticket_id: int) -> TicketResponse:
        ticket = await _get_ticket(database, ticket_id, include_archived=True)
        await ticket.restore()
        return TicketResponse.from_ticket(ticket)


app = create_app(Path(os.environ.get("TICKETS_DATABASE", "maintenance.sqlite3")))
