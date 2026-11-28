from examples.features._support import apply_initial, cli, project
import sqlite3


with project() as root:
    apply_initial(root)
    with sqlite3.connect(root / "narabi.sqlite3") as connection:
        connection.execute("ALTER TABLE entry ADD COLUMN unexpected TEXT")
    result = cli(root, "status", check=False)
    assert result.returncode != 0
    assert "Drift: add_column on entry" in result.stdout
