import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(
    importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"),
    "requires FastAPI and httpx",
)
class FastAPIExampleTests(unittest.IsolatedAsyncioTestCase):
    async def test_maintenance_ticket_workflow(self):
        from httpx import ASGITransport, AsyncClient

        from examples.domain.maintenance_api.app import create_app

        with TemporaryDirectory() as directory:
            app = create_app(Path(directory) / "tickets.sqlite3")
            async with app.router.lifespan_context(app):
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test",
                ) as client:
                    with self.assertLogs("uvicorn.error", level="DEBUG") as create_log:
                        response = await client.post("/tickets", json={
                            "title": "  Replace light  ", "reporter": "reporter@example.com",
                        })
                    self.assertIn("reporter=<redacted>", "\n".join(create_log.output))
                    self.assertNotIn("reporter@example.com", "\n".join(create_log.output))
                    self.assertEqual(response.status_code, 201)
                    ticket = response.json()
                    self.assertEqual(ticket["title"], "Replace light")
                    self.assertFalse(ticket["resolved"])
                    self.assertNotIn("reporter", ticket)
                    url = f"/tickets/{ticket['id']}"
                    self.assertEqual((await client.get(url)).json(), ticket)
                    self.assertEqual((await client.get("/tickets")).json(), [ticket])

                    with self.assertLogs("uvicorn.error", level="INFO") as audit:
                        archived = await client.delete(url)
                        self.assertEqual(archived.status_code, 204)
                        self.assertEqual((await client.get(url)).status_code, 404)
                        self.assertEqual((await client.get("/tickets")).json(), [])
                        restored = await client.patch(f"{url}/restore")
                        self.assertEqual(restored.status_code, 200)
                        self.assertEqual(restored.json(), ticket)
                    self.assertEqual([event.getMessage() for event in audit.records], [
                        f"Ticket {ticket['id']} committed (archived)",
                        f"Ticket {ticket['id']} committed (open)",
                    ])
                    self.assertEqual((await client.get("/tickets")).json(), [ticket])

                    resolved = await client.patch(f"{url}/resolve")
                    self.assertEqual(resolved.status_code, 200)
                    self.assertTrue(resolved.json()["resolved"])
                    self.assertEqual((await client.get("/tickets")).json(), [])
                    self.assertEqual((await client.get("/tickets/999")).status_code, 404)

                    invalid = await client.post("/tickets", json={"title": "   "})
                    self.assertEqual(invalid.status_code, 422)
                    self.assertEqual(invalid.json()["detail"][0]["field"], "title")


    async def test_opening_previous_example_database_preserves_tickets(self):
        from httpx import ASGITransport, AsyncClient

        from examples.domain.maintenance_api.app import create_app
        from narabi import Database

        with TemporaryDirectory() as directory:
            path = Path(directory) / "tickets.sqlite3"
            database = Database("sqlite", path)
            await database.execute(
                "CREATE TABLE tickets (id INTEGER PRIMARY KEY, title TEXT NOT NULL, resolved BOOLEAN NOT NULL)"
            )
            await database.execute("INSERT INTO tickets VALUES (42, 'Replace light', FALSE)")
            app = create_app(path)
            async with app.router.lifespan_context(app):
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test",
                ) as client:
                    self.assertEqual((await client.get("/tickets/42")).json()["title"], "Replace light")
                    self.assertEqual((await client.delete("/tickets/42")).status_code, 204)
