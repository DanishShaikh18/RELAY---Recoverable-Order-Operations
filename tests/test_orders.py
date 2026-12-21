import sqlite3
from contextlib import closing

import pytest

from relay.orders import seed_o7


def test_fresh_seed_is_reproducible_and_preserved(tmp_path):
    for name in ("first", "second"):
        directory = tmp_path / name
        seed_o7(directory)
        with pytest.raises(FileExistsError):
            seed_o7(directory)
        with closing(sqlite3.connect(directory / "orders.db")) as db:
            assert db.execute("SELECT * FROM orders").fetchall() == [("O7", "C7")]
            assert db.execute("SELECT * FROM lines ORDER BY line_id").fetchall() == [
                (
                    "B1",
                    "O7",
                    "keyboard",
                    "black",
                    "Black keyboard",
                    1,
                    "paid",
                    "unshipped",
                    300000,
                    1,
                ),
                (
                    "W1",
                    "O7",
                    "keyboard",
                    "white",
                    "White keyboard",
                    1,
                    "paid",
                    "unshipped",
                    250000,
                    1,
                ),
            ]
