import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4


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

    prepare_storage(directory)


def prepare_storage(directory):
    """Upgrade a Phase 1 fixture once, before accepting refund work."""
    from relay.provider import Provider

    with transaction(directory) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='offers'").fetchone():
            return
        provider = Provider(directory)
        if not provider.path.exists():
            provider.initialize()
        db.execute("""CREATE TABLE offers (
            case_id TEXT PRIMARY KEY, owner TEXT NOT NULL, offer_id TEXT UNIQUE NOT NULL,
            line_id TEXT NOT NULL REFERENCES lines, amount_paise INTEGER NOT NULL,
            version INTEGER NOT NULL
        )""")
        db.execute("""CREATE TABLE operations (
            operation_id TEXT PRIMARY KEY, case_id TEXT NOT NULL UNIQUE REFERENCES offers,
            offer_id TEXT NOT NULL, line_id TEXT NOT NULL UNIQUE REFERENCES lines,
            amount_paise INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            reservations INTEGER NOT NULL DEFAULT 0 CHECK (reservations BETWEEN 0 AND 2),
            receipt_id TEXT
        )""")


@contextmanager
def transaction(directory):
    path = (directory / "orders.db").resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(path, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        yield db


def owned_offer(db, case, owner):
    row = db.execute(
        "SELECT * FROM offers WHERE case_id=? AND owner=?", (case, owner)
    ).fetchone()
    if row is None:
        raise ValueError("Unknown case for this customer")
    return row


def offer_line(directory, case, owner, line):
    with transaction(directory) as db:
        existing = db.execute(
            "SELECT * FROM offers WHERE case_id=?", (case,)
        ).fetchone()
        if existing:
            offer = owned_offer(db, case, owner)
            if offer["line_id"] != line:
                raise ValueError("Case already has a different offer")
            return offer
        item = db.execute(
            """SELECT lines.* FROM lines JOIN orders USING(order_id)
                             WHERE owner=? AND line_id=?""",
            (owner, line),
        ).fetchone()
        if item is None:
            raise ValueError("Unknown item for this customer")
        db.execute(
            "INSERT INTO offers VALUES (?, ?, ?, ?, ?, ?)",
            (case, owner, uuid4().hex, line, item["paid_paise"], item["version"]),
        )
        return owned_offer(db, case, owner)


class AlreadyCancelled(ValueError):
    pass


def cancel(directory, case, owner, offer_id):
    with transaction(directory) as db:
        offer = owned_offer(db, case, owner)
        if offer["offer_id"] != offer_id:
            raise ValueError("Offer has changed")
        line = offer["line_id"]
        existing = db.execute(
            "SELECT * FROM operations WHERE line_id=?", (line,)
        ).fetchone()
        if existing:
            if existing["case_id"] == case and existing["offer_id"] == offer_id:
                return existing["operation_id"]
            raise AlreadyCancelled("Line already cancelled")
        changed = db.execute(
            """UPDATE lines SET fulfilment_state='cancelled', version=version+1
            WHERE line_id=? AND version=? AND paid_paise=? AND quantity=1
            AND fulfilment_state='unshipped' AND payment_state='paid'
            AND order_id IN (SELECT order_id FROM orders WHERE owner=?)""",
            (line, offer["version"], offer["amount_paise"], owner),
        ).rowcount
        if changed != 1:
            raise ValueError("Offer is stale or line is ineligible")
        key = uuid4().hex
        db.execute(
            """INSERT INTO operations (operation_id, case_id, offer_id, line_id, amount_paise)
                      VALUES (?, ?, ?, ?, ?)""",
            (key, case, offer_id, line, offer["amount_paise"]),
        )
        return key
