"""Track facilities maintenance tickets with FastAPI and Actum."""

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

from record import Database, Increment, Length, Primary, ValidationError, after, normalize, table


logger = logging.getLogger("uvicorn.error")


@table.soft_delete(name="tickets")
class Ticket:
    id: Primary[int] = Increment()
    title: Length[str, 3, 120]
    resolved: bool = False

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


class TicketRequest(BaseModel):
    title: str


class TicketResponse(TicketRequest):
    id: int
    resolved: bool


def create_app(path: Path) -> FastAPI:
    database = Database("sqlite", path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with database.transaction():
            await database.execute(
                """
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    resolved BOOLEAN NOT NULL,
                    deleted_at TEXT
                )
                """
            )
            columns = await database.execute("PRAGMA table_info(tickets)", fetch=True)
            if not any(column[1] == "deleted_at" for column in columns):
                await database.execute("ALTER TABLE tickets ADD COLUMN deleted_at TEXT")
        yield

    app = FastAPI(title="Facilities Maintenance", lifespan=lifespan)

    async def get_ticket(ticket_id: int, *, include_archived=False):
        tickets = Ticket.where(db=database, id=ticket_id)
        if include_archived:
            tickets = tickets.with_deleted
        ticket = await tickets.first()
        if ticket is None:
            raise HTTPException(status_code=404, detail="Ticket not found")
        return ticket

    @app.post("/tickets", status_code=201)
    async def create_ticket(request: TicketRequest) -> TicketResponse:
        try:
            ticket = await Ticket.create(title=request.title, db=database)
        except ValidationError as error:
            raise HTTPException(
                status_code=422,
                detail=[{"field": item.field, "message": item.message} for item in error.errors],
            ) from error
        return TicketResponse.model_validate(ticket.to_dict())

    @app.get("/tickets")
    async def list_open_tickets() -> list[TicketResponse]:
        tickets = await Ticket.where(db=database, resolved=False)
        return [TicketResponse.model_validate(ticket.to_dict()) for ticket in tickets]

    @app.get("/tickets/{ticket_id}")
    async def find_ticket(ticket_id: int) -> TicketResponse:
        ticket = await get_ticket(ticket_id)
        return TicketResponse.model_validate(ticket.to_dict())

    @app.patch("/tickets/{ticket_id}/resolve")
    async def resolve_ticket(ticket_id: int) -> TicketResponse:
        ticket = await get_ticket(ticket_id)
        await ticket.update(resolved=True)
        return TicketResponse.model_validate(ticket.to_dict())

    @app.delete("/tickets/{ticket_id}", status_code=204)
    async def archive_ticket(ticket_id: int) -> Response:
        ticket = await get_ticket(ticket_id)
        if not await ticket.delete():
            raise HTTPException(status_code=404, detail="Ticket not found")
        return Response(status_code=204)

    @app.patch("/tickets/{ticket_id}/restore")
    async def restore_ticket(ticket_id: int) -> TicketResponse:
        ticket = await get_ticket(ticket_id, include_archived=True)
        await ticket.restore()
        return TicketResponse.model_validate(ticket.to_dict())

    return app


app = create_app(Path(os.environ.get("TICKETS_DATABASE", "maintenance.sqlite3")))
