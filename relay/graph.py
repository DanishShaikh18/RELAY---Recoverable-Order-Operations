import json
import os
import sqlite3
from contextlib import closing, contextmanager
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from relay.agent import interpret, matches
from relay.orders import cancel, offer_line, transaction
from relay.provider import Provider
from relay.recovery import recover


class State(TypedDict, total=False):
    case: str
    owner: str
    request: str
    model: str
    interpretation: dict
    fault: dict
    offer: dict
    decision: str
    result: dict


def register(directory, case, owner, *, start=None):
    with transaction(directory) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS cases (case_id TEXT PRIMARY KEY, owner TEXT NOT NULL)"
        )
        if "start" not in {r["name"] for r in db.execute("PRAGMA table_info(cases)")}:
            db.execute("ALTER TABLE cases ADD COLUMN start TEXT")
        if not db.execute("SELECT 1 FROM orders WHERE owner=?", (owner,)).fetchone():
            raise ValueError("Unknown customer")
        if db.execute("SELECT 1 FROM offers WHERE case_id=?", (case,)).fetchone():
            raise ValueError("Case already exists")
        try:
            db.execute(
                "INSERT INTO cases (case_id,owner,start) VALUES (?,?,?)",
                (case, owner, json.dumps(start) if start else None),
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("Case already exists") from error


def read_db(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def authorize(directory, case, owner):
    with read_db(directory / "orders.db") as db:
        registered = db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='cases'"
        ).fetchone()
        if registered:
            entry = db.execute(
                "SELECT owner FROM cases WHERE case_id=?", (case,)
            ).fetchone()
            if entry:
                if entry["owner"] != owner:
                    raise ValueError("Unknown case for this customer")
                return "graph"
        # Phase 2 wrote operations before the case registry existed.
        if db.execute(
            """SELECT 1 FROM offers JOIN operations USING(case_id,offer_id)
                       WHERE case_id=? AND owner=?""",
            (case, owner),
        ).fetchone():
            return "legacy"
        raise ValueError("Unknown case for this customer")


def owned_items(directory, owner):
    with read_db(directory / "orders.db") as db:
        return [
            dict(row)
            for row in db.execute(
                "SELECT line_id,item_type,color,description FROM lines JOIN orders USING(order_id) WHERE owner=? ORDER BY line_id",
                (owner,),
            )
        ]


def inspect_case(directory, case, owner):
    authorize(directory, case, owner)
    with read_db(directory / "orders.db") as db:
        lines = [
            dict(r)
            for r in db.execute(
                "SELECT lines.* FROM lines JOIN orders USING(order_id) WHERE owner=? ORDER BY line_id",
                (owner,),
            )
        ]
        op = db.execute("SELECT * FROM operations WHERE case_id=?", (case,)).fetchone()
        offer = db.execute("SELECT * FROM offers WHERE case_id=?", (case,)).fetchone()
    ledger = []
    if op:
        try:
            with read_db(directory / "provider.db") as db:
                ledger = [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM ledger WHERE operation_id=?",
                        (op["operation_id"],),
                    )
                ]
        except sqlite3.OperationalError:
            # Unknown is different from an authoritative empty result.
            ledger = None
    return {
        "lines": lines,
        "offer": dict(offer) if offer else None,
        "operation": dict(op) if op else None,
        "ledger": ledger,
    }


@contextmanager
def workflow(directory, provider=None, call=None):
    def investigate(s):
        return {
            "interpretation": interpret(
                s["request"],
                lambda: owned_items(directory, s["owner"]),
                s.get("model", "scripted"),
                call=call,
            )
        }

    def clarify(s):
        items = owned_items(directory, s["owner"])
        answer = interrupt({"kind": "clarification", "choices": items})
        selected = matches("cancel " + answer["choice"], items)
        return {
            "interpretation": {
                **s["interpretation"],
                "line": selected[0] if len(selected) == 1 else None,
            }
        }

    def prepare(s):
        row = offer_line(directory, s["case"], s["owner"], s["interpretation"]["line"])
        return {"offer": dict(row)}

    def approval(s):
        answer = interrupt({"kind": "approval", **s["offer"]})
        if answer["offer_id"] != s["offer"]["offer_id"] or answer["decision"] not in (
            "approve",
            "reject",
        ):
            raise ValueError("Invalid approval")
        return {"decision": answer["decision"]}

    def mutate(s):
        if s["decision"] == "reject":
            return {"result": {"case": "rejected"}}
        try:
            cancel(directory, s["case"], s["owner"], s["offer"]["offer_id"])
        except ValueError as error:
            return {"result": {"case": "denied", "message": str(error)}}
        return {}

    def reconcile(s):
        def stop(boundary, attempt):
            if s.get("fault") == {"boundary": boundary, "submission": attempt}:
                os._exit(73)

        return {
            "result": recover(
                directory, s["case"], s["owner"], provider or Provider(directory), stop
            )
        }

    graph = StateGraph(State)
    for fn in (investigate, clarify, prepare, approval, mutate, reconcile):
        graph.add_node(fn.__name__, fn)
    graph.add_edge(START, "investigate")
    for node in ("investigate", "clarify"):
        graph.add_conditional_edges(
            node, lambda s: "prepare" if s["interpretation"]["line"] else "clarify"
        )
    graph.add_edge("prepare", "approval")
    graph.add_edge("approval", "mutate")
    graph.add_conditional_edges(
        "mutate", lambda s: END if s.get("result") else "reconcile"
    )
    graph.add_edge("reconcile", END)
    with SqliteSaver.from_conn_string(str(directory / "checkpoints.db")) as saver:
        yield graph.compile(checkpointer=saver)


def advance(
    directory,
    case,
    owner,
    initial=None,
    answer=None,
    fixture=None,
    *,
    provider=None,
    call=None,
):
    if authorize(directory, case, owner) == "legacy":
        if initial or answer:
            raise ValueError("Legacy operation already approved")
        return recover(directory, case, owner, Provider(directory))
    config = {"configurable": {"thread_id": case}}
    with workflow(directory, provider, call) as graph:
        snap = graph.get_state(config)
        if initial is not None and (snap.values or snap.next):
            raise ValueError("Case already started")
        value = initial
        if not snap.values and not snap.next and value is None:
            with read_db(directory / "orders.db") as db:
                row = db.execute(
                    "SELECT * FROM cases WHERE case_id=? AND owner=?", (case, owner)
                ).fetchone()
                has_offer = db.execute(
                    "SELECT 1 FROM offers WHERE case_id=?", (case,)
                ).fetchone()
                if dict(row).get("start") and not has_offer:
                    value = json.loads(row["start"])
        if value is not None:
            value = {**value, "case": case, "owner": owner}
        while True:
            if snap.interrupts:
                prompt = snap.interrupts[0].value
                if prompt["kind"] == "clarification":
                    if answer is None:
                        return {
                            "case": "awaiting_clarification",
                            "calls": snap.values["interpretation"]["calls"],
                            **prompt,
                        }
                    if not isinstance(answer.get("choice"), str) or answer[
                        "choice"
                    ] not in [r["line_id"] for r in prompt["choices"]]:
                        raise ValueError("Choose a displayed line ID")
                    graph.invoke(Command(resume=answer), config, durability="sync")
                    answer = None
                    snap = graph.get_state(config)
                    continue
                if (
                    fixture
                    and prompt["line_id"] == fixture["line_id"]
                    and prompt["amount_paise"] == fixture["amount_paise"]
                ):
                    answer = {
                        "offer_id": prompt["offer_id"],
                        "decision": fixture["decision"],
                    }
                    fixture = None
                if answer is None:
                    return {
                        "case": "awaiting_approval",
                        "calls": snap.values.get("interpretation", {}).get("calls", 0),
                        **prompt,
                    }
                if answer.get("offer_id") != prompt["offer_id"] or answer.get(
                    "decision"
                ) not in ("approve", "reject"):
                    raise ValueError(
                        "Supply the displayed offer ID and approve or reject"
                    )
                value = Command(resume=answer)
                answer = None
            elif answer is not None:
                raise ValueError("No approval pending")
            elif not snap.next and snap.values:
                return snap.values["result"]
            elif value is None and not snap.values and not snap.next:
                raise ValueError("No checkpoint available")
            graph.invoke(value, config, durability="sync")
            value = None
            snap = graph.get_state(config)
