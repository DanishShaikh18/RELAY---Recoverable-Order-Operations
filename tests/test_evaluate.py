import json
import sys
from copy import deepcopy

import pytest

from relay import evaluate
from relay.evaluate import DATA, evidence, run_case, score
from relay.graph import register
from relay.orders import cancel, offer_line, seed_o7, transaction
from relay.provider import Provider
from relay.recovery import recover


def test_local_evaluation_requires_model_replies(monkeypatch, capsys):
    def unavailable(messages):
        raise OSError("inference unavailable")

    monkeypatch.setattr(evaluate, "local_call", unavailable)
    monkeypatch.setattr(
        sys, "argv", ["relay.evaluate", "--model", "local", "--case", "E01"]
    )
    with pytest.raises(SystemExit, match="Incomplete local evaluation"):
        evaluate.main()
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["model_replies"] == 0 and summary["calls"] == 3


@pytest.mark.parametrize(
    "row",
    [json.loads(s) for s in DATA.read_text(encoding="utf-8-sig").splitlines()],
    ids=lambda r: r["id"],
)
def test_release_scenarios(tmp_path, row):
    result = run_case(tmp_path / "case", row, "graph")
    assert result["correct"] and result["interpretation"], result


def test_evaluator_detects_equal_price_wrong_line_and_sibling_change(tmp_path):
    directory = tmp_path / "case"
    seed_o7(directory)
    with transaction(directory) as db:
        db.execute("UPDATE lines SET paid_paise=250000")
    before = evidence(directory)[0]
    row = {"id": "E11", "line": "W1", "variant": "same_price"}
    register(directory, "E11", "C7")
    offer = offer_line(directory, "E11", "C7", "W1")
    cancel(directory, "E11", "C7", offer["offer_id"])
    result = recover(directory, "E11", "C7", Provider(directory))
    after = evidence(directory)
    assert score(row, before, after, result, offer["offer_id"])["correct"]
    wrong = deepcopy(after)
    wrong[2][0]["line_id"] = "B1"
    measured = score(row, before, wrong, result, offer["offer_id"])
    assert not measured["correct"] and measured["false_success"] == 1
    after[0]["B1"]["version"] += 1
    assert score(row, before, after, result, offer["offer_id"])["unauthorized"] == 1


def test_unavailable_lookup_scenario_rejects_unexpected_refund(tmp_path):
    directory = tmp_path / "case"
    row = {
        "id": "E13",
        "variant": "unknown",
        "line": "W1",
        "split": "development",
        "request": "cancel W1",
    }
    assert run_case(directory, row, "graph")["correct"]
    after = evidence(directory)
    before = deepcopy(after[0])
    before["W1"].update(fulfilment_state="unshipped", version=1)
    op = after[1][0]
    after[2].append({**op, "receipt_id": "unexpected"})
    result = {"case": "review", "message": "refund pending review"}
    assert not score(row, before, after, result, op["offer_id"])["correct"]
