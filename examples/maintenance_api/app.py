"""Track facilities maintenance tickets with FastAPI and Actum."""

from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from record import Database, Increment, Length, Primary, ValidationError, normalize, table


@table(name="tickets")
class Ticket:
    id: Primary[int] = Increment()
    title: Length[str, 3, 120]
    resolved: bool = False

    @normalize("title")
    def trim(title):
        return title.strip()


class TicketRequest(BaseModel):
    title: str


class TicketResponse(TicketRequest):
    id: int
    resolved: bool


def create_app(path: Path) -> FastAPI:
    database = Database("sqlite", path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await database.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                resolved BOOLEAN NOT NULL
            )
            """
        )
        yield

    app = FastAPI(title="Facilities Maintenance", lifespan=lifespan)

    async def get_ticket(ticket_id: int):
        ticket = await Ticket.find(ticket_id, db=database)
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

    return app


app = create_app(Path(os.environ.get("TICKETS_DATABASE", "maintenance.sqlite3")))
