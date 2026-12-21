import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from multiprocessing import get_context
from threading import Barrier

import pytest

from relay.orders import AlreadyCancelled, cancel, offer_line, seed_o7, transaction
from relay.provider import Provider
from relay.recovery import recover


@pytest.fixture
def directory(tmp_path):
    path = tmp_path / "case"
    seed_o7(path)
    return path


def offer(path, case="A"):
    return offer_line(path, case, "C7", "W1")["offer_id"]


def crash_worker(path, approved, boundary, attempt):
    cancel(path, "A", "C7", approved)
    if boundary == "local_commit":
        os._exit(73)

    def stop(point, number):
        if (point, number) == (boundary, attempt):
            os._exit(73)

    recover(path, "A", "C7", Provider(path), stop)


def crash(path, approved, boundary, attempt=1):
    process = get_context("spawn").Process(
        target=crash_worker, args=(path, approved, boundary, attempt)
    )
    process.start()
    process.join(20)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 73


def operation(path):
    with transaction(path) as db:
        (row,) = db.execute("SELECT * FROM operations").fetchall()
        return row


def test_local_commit(directory):
    approved = offer(directory)
    other = offer(directory, "B")
    crash(directory, approved, "local_commit")
    assert (
        cancel(directory, "A", "C7", approved) == operation(directory)["operation_id"]
    )
    with pytest.raises(AlreadyCancelled):
        cancel(directory, "B", "C7", other)
    with pytest.raises(ValueError, match="no approved cancellation"):
        recover(directory, "B", "C7", Provider(directory))
    assert recover(directory, "A", "C7", Provider(directory))["case"] == "completed"


@pytest.mark.parametrize(
    "second,expected",
    [
        (None, "completed"),
        ("after_provider_commit_before_response", "completed"),
        ("after_reservation_before_send", "review"),
    ],
)
def test_reservation_crash(directory, second, expected):
    approved = offer(directory)
    provider = Provider(directory)
    crash(directory, approved, "after_reservation_before_send")
    op = operation(directory)
    key = op["operation_id"]
    assert op["reservations"] == 1
    assert provider.lookup(key) is None
    if second:
        crash(directory, approved, second, 2)
    result = recover(directory, "A", "C7", provider)
    assert result["case"] == expected
    assert operation(directory)["reservations"] == 2
    if expected == "completed":
        assert provider.lookup(key)["receipt_id"] == result["receipt_id"]
    else:
        assert result["message"] == "refund pending review"
        assert provider.lookup(key) is None


@pytest.mark.parametrize("failure", ["unavailable", "wrong_line", "wrong_amount"])
def test_review(directory, failure):
    key = cancel(directory, "A", "C7", offer(directory))
    provider = Provider(directory)
    if failure == "unavailable":
        provider.path.unlink()
    else:
        provider.submit(
            key,
            "B1" if failure == "wrong_line" else "W1",
            1 if failure == "wrong_amount" else 250000,
        )
    assert recover(directory, "A", "C7", provider) == {
        "case": "review",
        "message": "refund pending review",
    }
    assert operation(directory)["reservations"] == 0
    with transaction(directory) as db:
        assert (
            db.execute(
                "SELECT fulfilment_state FROM lines WHERE line_id='W1'"
            ).fetchone()[0]
            == "cancelled"
        )


def test_key_binds_payload(directory):
    provider = Provider(directory)
    receipt = provider.submit("key", "W1", 250000)
    assert provider.submit("key", "W1", 250000) == receipt
    for line, amount in [("B1", 250000), ("W1", 300000)]:
        with pytest.raises(ValueError):
            provider.submit("key", line, amount)
    assert provider.lookup("key") == receipt


def test_two_cases_compete(directory):
    barrier = Barrier(2)
    with transaction(directory) as db:
        sibling = db.execute("SELECT * FROM lines WHERE line_id='B1'").fetchone()

    def worker(case):
        approved = offer(directory, case)
        barrier.wait(timeout=10)
        try:
            cancel(directory, case, "C7", approved)
        except AlreadyCancelled:
            return "already_cancelled"
        return recover(directory, case, "C7", Provider(directory))["case"]

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(worker, ("A", "B"))) == [
            "already_cancelled",
            "completed",
        ]
    op = operation(directory)
    with closing(Provider(directory).connect()) as db:
        (receipt,) = db.execute("SELECT * FROM ledger").fetchall()
        assert receipt["operation_id"] == op["operation_id"]
    with transaction(directory) as db:
        assert (
            db.execute("SELECT * FROM lines WHERE line_id='B1'").fetchone() == sibling
        )
        assert tuple(
            db.execute(
                "SELECT fulfilment_state,version FROM lines WHERE line_id='W1'"
            ).fetchone()
        ) == ("cancelled", 2)


@pytest.mark.parametrize(
    "mutation", ["payment_state='unpaid'", "fulfilment_state='shipped'", "quantity=2"]
)
def test_ineligible(directory, mutation):
    with transaction(directory) as db:
        db.execute(f"UPDATE lines SET {mutation} WHERE line_id='W1'")
    approved = offer(directory)
    with pytest.raises(ValueError, match="ineligible"):
        cancel(directory, "A", "C7", approved)
    with transaction(directory) as db:
        assert db.execute("SELECT COUNT(*) FROM operations").fetchone()[0] == 0


def test_wrong_owner_or_stale_offer(directory):
    approved = offer(directory)
    with pytest.raises(ValueError):
        cancel(directory, "A", "C8", approved)
    with pytest.raises(ValueError):
        cancel(directory, "A", "C7", "old-offer")
    with transaction(directory) as db:
        db.execute("UPDATE lines SET version=version+1 WHERE line_id='W1'")
    with pytest.raises(ValueError):
        cancel(directory, "A", "C7", approved)
    with transaction(directory) as db:
        assert db.execute("SELECT COUNT(*) FROM operations").fetchone()[0] == 0
