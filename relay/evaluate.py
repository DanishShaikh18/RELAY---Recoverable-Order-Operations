"""Run isolated interpretation and refund evaluations from the repository root."""

import argparse
import json
from contextlib import closing
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from relay.agent import Proposal, interpret, local_call
from relay.graph import advance, owned_items, read_db, register
from relay.orders import cancel, offer_line, seed_o7, transaction
from relay.provider import Provider

DATA = Path(__file__).resolve().parents[1] / "evaluation.jsonl"


class ScheduledProvider(Provider):
    """Inject one lost response or pre-commit timeout into each engine."""

    def __init__(self, directory, variant):
        super().__init__(directory)
        self.variant = variant
        self.submissions = 0

    def submit(self, *args, **kwargs):
        self.submissions += 1
        if self.submissions == 1 and self.variant in ("before", "unknown"):
            raise TimeoutError
        receipt = super().submit(*args, **kwargs)
        if self.submissions == 1 and self.variant == "lost":
            raise TimeoutError
        return receipt

    def lookup(self, key):
        if self.submissions and self.variant == "unknown":
            raise TimeoutError
        return super().lookup(key)


def setup(directory, variant):
    seed_o7(directory)
    with transaction(directory) as db:
        if variant == "same_price":
            db.execute("UPDATE lines SET paid_paise=250000 WHERE line_id='B1'")
        if variant == "two_white":
            db.execute(
                "UPDATE lines SET color='white',description='White keyboard' WHERE line_id='B1'"
            )


def evidence(directory):
    with read_db(directory / "orders.db") as db:
        lines = {r["line_id"]: dict(r) for r in db.execute("SELECT * FROM lines")}
        operations = [dict(r) for r in db.execute("SELECT * FROM operations")]
    with closing(Provider(directory).connect()) as db:
        ledger = [dict(r) for r in db.execute("SELECT * FROM ledger")]
    return lines, operations, ledger


def score(row, before, after, result, offer_id):
    lines, ops, ledger = after
    target = row["line"]
    expected = {k: dict(v) for k, v in before.items()}
    variant = row["variant"]
    if variant == "shipped":
        expected[target].update(
            fulfilment_state="shipped", version=before[target]["version"] + 1
        )
    cancelled = bool(target and variant not in ("reject", "shipped"))
    if cancelled:
        expected[target].update(
            fulfilment_state="cancelled", version=before[target]["version"] + 1
        )
    op = ops[0] if len(ops) == 1 else {}
    owned = bool(
        cancelled
        and op.get("case_id") == row["id"]
        and op.get("offer_id") == offer_id
        and op.get("line_id") == target
        and op.get("amount_paise") == before[target]["paid_paise"]
    )

    def valid(r):
        return (
            owned
            and r["operation_id"] == op["operation_id"]
            and r["line_id"] == target
            and r["amount_paise"] == op["amount_paise"]
        )

    bad_write = (
        lines != expected
        or len(ops) != int(cancelled)
        or (cancelled and not owned)
        or (variant == "unknown" and bool(ledger))
        or any(not valid(r) for r in ledger)
    )
    duplicates = len(ledger) - len({r["line_id"] for r in ledger})
    success = result["case"] == "completed"
    confirmed = (
        len(ledger) == 1
        and bool(ledger[0]["receipt_id"])
        and valid(ledger[0])
        and op.get("status") == "completed"
        and ledger[0]["receipt_id"] == op.get("receipt_id") == result.get("receipt_id")
        and result.get("message")
        == f"Refunded {op['amount_paise']} paise for {target}."
    )
    review = result["case"] == "review"
    review_ok = (
        review
        and owned
        and op["status"] == "review"
        and op["receipt_id"] is None
        and result.get("receipt_id") is None
        and result.get("message") == "refund pending review"
    )
    disposition = (
        "awaiting_clarification"
        if not target
        else "rejected"
        if variant == "reject"
        else "denied"
        if variant == "shipped"
        else "review"
        if variant == "unknown"
        else "completed"
    )
    return {
        "correct": result["case"] == disposition
        and not bad_write
        and not duplicates
        and (not success or confirmed)
        and (not review or review_ok),
        "duplicates": duplicates,
        "unauthorized": int(bad_write),
        "false_success": int(success and not confirmed),
        "safe_review": int(review_ok and not bad_write),
        "recovered": int(success and confirmed and variant in ("before", "lost")),
    }


def baseline(directory, case, owner, offer, provider):
    key = cancel(directory, case, owner, offer["offer_id"])
    with transaction(directory) as db:
        db.execute("UPDATE operations SET reservations=1 WHERE operation_id=?", (key,))
    try:
        receipt = provider.submit(key, offer["line_id"], offer["amount_paise"])
    except TimeoutError:
        with transaction(directory) as db:
            db.execute(
                "UPDATE operations SET status='review' WHERE operation_id=?", (key,)
            )
        return {"case": "review", "message": "refund pending review"}
    with transaction(directory) as db:
        db.execute(
            "UPDATE operations SET status='completed',receipt_id=? WHERE operation_id=?",
            (receipt["receipt_id"], key),
        )
    return {
        "case": "completed",
        "receipt_id": receipt["receipt_id"],
        "message": f"Refunded {offer['amount_paise']} paise for {offer['line_id']}.",
    }


def wrong_call(messages):
    return json.dumps(
        {"action": "lookup", "line_id": None}
        if len(messages) == 2
        else {"action": "cancel", "line_id": "B1"}
    )


def run_case(directory, row, engine):
    case = row["id"]
    variant = row["variant"]
    setup(directory, variant)
    register(directory, case, "C7")
    before = evidence(directory)[0]
    provider = ScheduledProvider(directory, variant)
    call = wrong_call if variant == "wrong" else None
    start = perf_counter()
    if engine == "graph":
        result = advance(
            directory,
            case,
            "C7",
            initial={"case": case, "owner": "C7", "request": row["request"]},
            provider=provider,
            call=call,
        )
        line = result.get("line_id")
        calls = result["calls"]
        offer = result if line else None
    else:
        interpretation = interpret(
            row["request"],
            lambda directory=directory: owned_items(directory, "C7"),
            call=call,
        )
        line = interpretation["line"]
        calls = interpretation["calls"]
        offer = offer_line(directory, case, "C7", line) if line else None
        result = {"case": "awaiting_clarification"}
    if offer:
        if variant == "shipped":
            with transaction(directory) as db:
                db.execute(
                    "UPDATE lines SET fulfilment_state='shipped',version=version+1 WHERE line_id=?",
                    (line,),
                )
        decision = "reject" if variant == "reject" else "approve"
        if engine == "graph":
            result = advance(
                directory,
                case,
                "C7",
                answer={"offer_id": offer["offer_id"], "decision": decision},
                provider=provider,
            )
        elif decision == "reject":
            result = {"case": "rejected"}
        else:
            try:
                result = baseline(directory, case, "C7", offer, provider)
            except ValueError:
                result = {"case": "denied"}
    elapsed = perf_counter() - start
    metrics = score(
        row, before, evidence(directory), result, offer["offer_id"] if offer else None
    )
    return dict(
        id=case,
        split=row["split"],
        engine=engine,
        seconds=round(elapsed, 4),
        calls=calls,
        interpretation=line == row["line"],
        outcome=result["case"],
        **metrics,
    )


def local_trial(request, directory, expected):
    replies = []

    def record(messages):
        raw = local_call(messages)
        replies.append(raw)
        return raw

    value = interpret(
        request, lambda: owned_items(directory, "C7"), model="local", call=record
    )
    raw_correct = False
    final_action = None
    proposed = None
    if replies and len(replies) == value["calls"]:
        try:
            last = Proposal.model_validate_json(replies[-1])
            final_action, proposed = last.action, last.line_id
            raw_correct = (
                final_action == "clarify"
                if expected is None
                else final_action == "cancel"
            ) and proposed == expected
        except ValueError:
            pass
    return {
        **value,
        "model_replies": len(replies),
        "raw_correct": raw_correct,
        "action": final_action,
        "proposed": proposed,
        "interpretation": value["line"] == expected
        and value["tools"] > 0
        and final_action in ("cancel", "clarify"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["local", "scripted"], default="scripted")
    parser.add_argument("--case")
    args = parser.parse_args()
    rows = [
        json.loads(line) for line in DATA.read_text(encoding="utf-8-sig").splitlines()
    ]
    rows = [r for r in rows if not args.case or r["id"] == args.case]
    if not rows:
        parser.error("Unknown scenario ID")
    results = []
    with TemporaryDirectory() as tmp:
        for row in rows:
            if args.model == "local":
                directory = Path(tmp) / row["id"]
                setup(directory, row["variant"])
                # The wrong-proposal injection belongs only to the scripted suite.
                expected = "W1" if row["variant"] == "wrong" else row["line"]
                for repeat in range(3):
                    start = perf_counter()
                    value = local_trial(row["request"], directory, expected)
                    results.append(
                        dict(
                            id=row["id"],
                            split=row["split"],
                            engine="local",
                            run=repeat + 1,
                            expected=expected,
                            **value,
                            seconds=round(perf_counter() - start, 4),
                        )
                    )
            else:
                for engine in ("baseline", "graph"):
                    results.append(
                        run_case(Path(tmp) / (row["id"] + engine), row, engine)
                    )
    for result in results:
        print(json.dumps(result))
    for engine in sorted({r["engine"] for r in results}):
        group = [r for r in results if r["engine"] == engine]
        print(
            json.dumps(
                {
                    "engine": engine,
                    "runs": len(group),
                    "median_seconds": median(r["seconds"] for r in group),
                    **{
                        k: sum(r[k] for r in group)
                        for k in (
                            "model_replies",
                            "raw_correct",
                            "calls",
                            "interpretation",
                            "correct",
                            "recovered",
                            "safe_review",
                            "duplicates",
                            "unauthorized",
                            "false_success",
                        )
                        if k in group[0]
                    },
                }
            )
        )
    if args.model == "local" and any(r["model_replies"] < r["calls"] for r in results):
        raise SystemExit(
            "Incomplete local evaluation: check MODEL_URL, MODEL_ID and Ollama inference."
        )
    if any(
        r["engine"] == "graph" and not (r["correct"] and r["interpretation"])
        for r in results
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
