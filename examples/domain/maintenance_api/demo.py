"""Exercise the ticket API locally without starting an HTTP server.

Inputs: A title and optional reporter are sent to the ticket API in a temporary
database.

Output: The create, list, and resolve responses are printed. The reporter is omitted.

The in-process HTTP client runs the real FastAPI request handlers and application
lifespan.
"""

from asyncio import run
from http import HTTPStatus
from pathlib import Path
from tempfile import TemporaryDirectory

from httpx import ASGITransport, AsyncClient

from .app import create_app


async def main():
    with TemporaryDirectory() as directory:
        app = create_app(Path(directory) / "tickets.sqlite3")
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test",
        ) as client:
            created = await client.post("/tickets", json={
                "title": "Replace the hallway light",
                "reporter": "reporter@example.com",
            })
            assert created.status_code == HTTPStatus.CREATED
            ticket = created.json()
            assert "reporter" not in ticket
            print("Created:", ticket)

            listing = await client.get("/tickets")
            assert listing.status_code == HTTPStatus.OK and listing.json() == [ticket]
            print("Open tickets:", listing.json())

            resolved = await client.patch(f"/tickets/{ticket['id']}/resolve")
            assert resolved.status_code == HTTPStatus.OK and resolved.json()["resolved"]
            print("Resolved:", resolved.json())


if __name__ == "__main__":
    run(main())
