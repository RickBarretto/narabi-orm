from examples.features._support import apply_initial, cli, project
import sqlite3


with project() as root:
    apply_initial(root)
    cli(root, "seed")
    models = root / "models.py"
    models.write_text(models.read_text().replace(
        "    name: Personal[str]", "    name: Personal[str]\n    note: str | None = None"
    ))
    cli(root, "migration", "create", "add_note")
    cli(root, "migrate")
    cli(root, "rollback")
    with sqlite3.connect(root / "narabi.sqlite3") as connection:
        assert connection.execute("SELECT * FROM entry").fetchall() == [(1, "demo entry")]
    assert "Pending: 000002_add_note" in cli(root, "status").stdout
