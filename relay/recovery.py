import sqlite3
from functools import partial

from relay.orders import owned_offer, transaction


def recover(directory, case, owner, provider, fault=lambda boundary, attempt: None):
    """Reconcile the case's durable operation, reserving at most two submissions."""
    while True:
        with transaction(directory) as db:
            offer = owned_offer(db, case, owner)
            op = db.execute(
                "SELECT * FROM operations WHERE case_id=? AND offer_id=?",
                (case, offer["offer_id"]),
            ).fetchone()
            if op is None:
                raise ValueError("Case has no approved cancellation")
        if op["status"] == "completed":
            return {
                "case": "completed",
                "receipt_id": op["receipt_id"],
                "message": f"Refunded {op['amount_paise']} paise for {op['line_id']}.",
            }
        if op["status"] == "review":
            return {"case": "review", "message": "refund pending review"}

        key, line, amount = op["operation_id"], op["line_id"], op["amount_paise"]
        try:
            receipt = provider.lookup(key)
        except (sqlite3.Error, TimeoutError):
            outcome = "review"
        else:
            if receipt is None:
                outcome = "submit" if op["reservations"] < 2 else "review"
            elif (
                receipt["operation_id"],
                receipt["line_id"],
                receipt["amount_paise"],
            ) == (key, line, amount) and receipt["receipt_id"]:
                outcome = "completed"
            else:
                outcome = "review"

        with transaction(directory) as db:
            if outcome == "submit":
                reserved = db.execute(
                    """UPDATE operations SET reservations=reservations+1
                    WHERE operation_id=? AND status='pending' AND reservations=?""",
                    (key, op["reservations"]),
                ).rowcount
            else:
                db.execute(
                    """UPDATE operations SET status=?, receipt_id=?
                    WHERE operation_id=? AND status='pending' AND reservations=?""",
                    (
                        outcome,
                        receipt["receipt_id"] if outcome == "completed" else None,
                        key,
                        op["reservations"],
                    ),
                )
                continue
        if reserved:
            attempt = op["reservations"] + 1
            fault("after_reservation_before_send", attempt)
            try:
                provider.submit(
                    key,
                    line,
                    amount,
                    partial(fault, "after_provider_commit_before_response", attempt),
                )
            except (TimeoutError, sqlite3.Error):
                continue
