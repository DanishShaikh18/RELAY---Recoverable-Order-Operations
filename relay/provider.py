import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4


class Provider:
    def __init__(self, directory: Path):
        self.path = directory / "provider.db"

    def initialize(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE ledger (
                operation_id TEXT PRIMARY KEY, line_id TEXT NOT NULL,
                amount_paise INTEGER NOT NULL, receipt_id TEXT NOT NULL UNIQUE
            )""")

    def connect(self):
        db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True)
        db.row_factory = sqlite3.Row
        return db

    def lookup(self, key):
        with closing(self.connect()) as db:
            return db.execute(
                "SELECT * FROM ledger WHERE operation_id=?", (key,)
            ).fetchone()

    def submit(self, key, line, amount, after_commit=None):
        with closing(self.connect()) as db, db:
            db.execute(
                """INSERT INTO ledger VALUES (?, ?, ?, ?)
                          ON CONFLICT(operation_id) DO NOTHING""",
                (key, line, amount, uuid4().hex),
            )
            receipt = db.execute(
                "SELECT * FROM ledger WHERE operation_id=?", (key,)
            ).fetchone()
            if (receipt["line_id"], receipt["amount_paise"]) != (line, amount):
                raise ValueError("Operation key reused with a different refund")
        if after_commit is not None:
            after_commit()
        return receipt
