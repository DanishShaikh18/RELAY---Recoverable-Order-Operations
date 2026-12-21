import json

import pytest

from relay.agent import interpret
from relay.graph import advance, owned_items, register
from relay.orders import seed_o7


@pytest.fixture
def directory(tmp_path):
    path = tmp_path / "o7"
    seed_o7(path)
    return path


@pytest.mark.parametrize(
    "request_text,proposal",
    [
        ("cancel the white keyboard", "B1"),
        ("cancel my keyboard", "W1"),
        ("cancel W1", "X99"),
        ("do not cancel W1", "W1"),
        ("cancel W1 and B1", "W1"),
    ],
)
def test_bad_selection(directory, request_text, proposal):
    replies = iter(
        [
            {"action": "lookup", "line_id": None},
            {"action": "cancel", "line_id": proposal},
        ]
    )
    result = interpret(
        request_text,
        lambda: owned_items(directory, "C7"),
        call=lambda _: json.dumps(next(replies)),
    )
    assert result == {"line": None, "calls": 2, "tools": 1}


def test_budgets(directory):
    lookup = lambda: owned_items(directory, "C7")
    assert (
        interpret("cancel W1", lookup, call=lambda _: '{"unexpected":true}')["calls"]
        == 2
    )
    repeat = interpret(
        "cancel W1", lookup, call=lambda _: '{"action":"lookup","line_id":null}'
    )
    assert repeat == {"line": None, "calls": 4, "tools": 4}

    def timeout(_):
        raise TimeoutError

    assert interpret("cancel W1", lookup, call=timeout) == {
        "line": None,
        "calls": 1,
        "tools": 0,
    }


def test_clarify_before_offer(directory):
    register(directory, "C", "C7")
    prompt = advance(
        directory,
        "C",
        "C7",
        initial={"case": "C", "owner": "C7", "request": "cancel my keyboard"},
    )
    assert prompt["case"] == "awaiting_clarification"
    prompt = advance(directory, "C", "C7", answer={"choice": "B1"})
    assert prompt["case"] == "awaiting_approval" and prompt["line_id"] == "B1"


def test_duplicate_color(directory):
    items = owned_items(directory, "C7")
    items[0]["color"] = "white"
    assert interpret("cancel white keyboard", lambda: items)["line"] is None
