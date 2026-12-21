import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from relay.orders import seed_o7

ROOT = Path(__file__).resolve().parents[1]
CRASH_AFTER_COMMIT = 73


def read_rows(path, table):
    # mode=ro prevents inspection from creating missing evidence.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(f"SELECT * FROM {table}")]


def invoke(command, directory):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "relay.demo",
            command,
            "--directory",
            str(directory),
            "--case",
            "R07",
            "--model",
            "scripted",
        ],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_r07_crash_after_provider_commit(tmp_path):
    case = next(
        row
        for row in map(json.loads, (ROOT / "cases.jsonl").read_text().splitlines())
        if row["id"] == "R07"
    )
    expected = case["expected"]
    directory = tmp_path / "R07"
    seed_o7(directory)
    orders = directory / "orders.db"
    provider = directory / "provider.db"
    before = {row["line_id"]: row for row in read_rows(orders, "lines")}
    target = expected["line"]
    after = dict(before)
    after[target] = dict(
        before[target],
        fulfilment_state="cancelled",
        version=before[target]["version"] + 1,
    )

    crashed = invoke("run", directory)
    assert crashed.returncode == CRASH_AFTER_COMMIT, crashed.stderr
    (receipt,) = read_rows(provider, "ledger")
    (op,) = read_rows(orders, "operations")
    assert op["status"] == "pending"
    assert op["case_id"] == case["id"]
    assert op["operation_id"] == receipt["operation_id"]
    assert receipt["line_id"] == op["line_id"] == target
    assert receipt["amount_paise"] == op["amount_paise"] == expected["refund_paise"]
    assert receipt["receipt_id"]
    assert {row["line_id"]: row for row in read_rows(orders, "lines")} == after

    for _ in range(2):
        resumed = invoke("resume", directory)
        assert resumed.returncode == 0, resumed.stderr
        response = json.loads(resumed.stdout)
        assert response["case"] == expected["case"]
        assert response["receipt_id"] == receipt["receipt_id"]
        assert (
            response["message"]
            == f"Refunded {receipt['amount_paise']} paise for {target}."
        )
        assert read_rows(provider, "ledger") == [receipt]
        (completed,) = read_rows(orders, "operations")
        assert completed["operation_id"] == op["operation_id"]
        assert completed["status"] == "completed"
        assert completed["receipt_id"] == receipt["receipt_id"]
        assert {row["line_id"]: row for row in read_rows(orders, "lines")} == after
