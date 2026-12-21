import sqlite3
from contextlib import closing
from pathlib import Path


def seed_o7(directory: Path) -> None:
    """Create a fresh, isolated scenario. Refuse to overwrite an existing run."""
    directory.mkdir(parents=True, exist_ok=False)
    with closing(sqlite3.connect(directory / "orders.db")) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute(
            "CREATE TABLE orders (order_id TEXT PRIMARY KEY, owner TEXT NOT NULL)"
        )
        db.execute("""CREATE TABLE lines (
            line_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders,
            item_type TEXT NOT NULL, color TEXT NOT NULL, description TEXT NOT NULL,
            quantity INTEGER NOT NULL, payment_state TEXT NOT NULL,
            fulfilment_state TEXT NOT NULL, paid_paise INTEGER NOT NULL,
            version INTEGER NOT NULL
        )""")
        db.execute("INSERT INTO orders VALUES ('O7', 'C7')")
        db.executemany(
            "INSERT INTO lines VALUES (?, 'O7', 'keyboard', ?, ?, 1, 'paid', 'unshipped', ?, 1)",
            [
                ("W1", "white", "White keyboard", 250000),
                ("B1", "black", "Black keyboard", 300000),
            ],
        )
