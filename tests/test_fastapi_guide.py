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

        from examples.maintenance_api.app import create_app

        with TemporaryDirectory() as directory:
            app = create_app(Path(directory) / "tickets.sqlite3")
            async with app.router.lifespan_context(app):
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test",
                ) as client:
                    response = await client.post("/tickets", json={"title": "  Replace light  "})
                    self.assertEqual(response.status_code, 201)
                    ticket = response.json()
                    self.assertEqual(ticket["title"], "Replace light")
                    self.assertFalse(ticket["resolved"])
                    url = f"/tickets/{ticket['id']}"
                    self.assertEqual((await client.get(url)).json(), ticket)
                    self.assertEqual((await client.get("/tickets")).json(), [ticket])

                    resolved = await client.patch(f"{url}/resolve")
                    self.assertEqual(resolved.status_code, 200)
                    self.assertTrue(resolved.json()["resolved"])
                    self.assertEqual((await client.get("/tickets")).json(), [])
                    self.assertEqual((await client.get("/tickets/999")).status_code, 404)

                    invalid = await client.post("/tickets", json={"title": "   "})
                    self.assertEqual(invalid.status_code, 422)
                    self.assertEqual(invalid.json()["detail"][0]["field"], "title")
