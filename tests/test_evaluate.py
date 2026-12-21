import json
from copy import deepcopy

import pytest

from relay.evaluate import DATA, evidence, run_case, score
from relay.graph import register
from relay.orders import cancel, offer_line, seed_o7, transaction
from relay.provider import Provider
from relay.recovery import recover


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
