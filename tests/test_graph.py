import json
import os
import subprocess
import sys

import pytest

from relay.orders import transaction


def cli(directory, *args, owner="C7", ok=True):
    p = subprocess.run(
        [sys.executable, "-m", "relay.demo", *args, "--directory", str(directory)],
        env={**os.environ, "RELAY_CUSTOMER": owner},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if ok:
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)
    assert p.returncode == 2, p.stderr


@pytest.mark.parametrize(
    "change,decision,outcome",
    [
        ("none", "approve", "completed"),
        ("none", "reject", "rejected"),
        ("replace", "approve", "denied"),
        ("ship", "approve", "denied"),
    ],
)
def test_paused_process(directory_path, change, decision, outcome):
    directory = directory_path
    prompt = cli(directory, "run", "--interactive")
    assert prompt["case"] == "awaiting_approval"
    assert (prompt["line_id"], prompt["amount_paise"]) == ("W1", 250000)
    before = cli(directory, "inspect")
    cli(directory, "resume", "--decision", "approve", "--offer-id", "old", ok=False)
    if change != "none":
        with transaction(directory) as db:
            if change == "replace":
                db.execute("UPDATE offers SET offer_id='replacement'")
            else:
                db.execute(
                    "UPDATE lines SET version=version+1,fulfilment_state='shipped' WHERE line_id='W1'"
                )
    result = cli(
        directory, "resume", "--decision", decision, "--offer-id", prompt["offer_id"]
    )
    assert result["case"] == outcome
    assert cli(directory, "resume") == result
    after = cli(directory, "inspect")
    if outcome != "completed":
        assert after["operation"] is None and after["ledger"] == []
        assert all(row["fulfilment_state"] != "cancelled" for row in after["lines"])
    if decision == "reject":
        assert before == after


@pytest.fixture
def directory_path(tmp_path):
    return tmp_path / "scenario"


def test_owner_and_existing_case(directory_path):
    cli(directory_path, "run", "--interactive")
    for command in ("inspect", "resume", "run"):
        cli(directory_path, command, owner="other", ok=False)
    cli(directory_path, "run", ok=False)
    assert cli(directory_path, "resume")["case"] == "awaiting_approval"


def test_phase2_case_remains_resumable(directory_path):
    from relay.graph import advance, inspect_case
    from relay.orders import cancel, offer_line, seed_o7

    seed_o7(directory_path)
    offer = offer_line(directory_path, "legacy", "C7", "W1")
    cancel(directory_path, "legacy", "C7", offer["offer_id"])
    with pytest.raises(ValueError):
        advance(directory_path, "legacy", "other")
    assert (
        inspect_case(directory_path, "legacy", "C7")["operation"]["status"] == "pending"
    )
    assert advance(directory_path, "legacy", "C7")["case"] == "completed"


def test_resume_registration_before_first_checkpoint(directory_path):
    from relay.graph import register
    from relay.orders import seed_o7

    seed_o7(directory_path)
    register(directory_path, "R07", "C7", start={"request": "Cancel B1"})
    prompt = cli(directory_path, "resume")
    assert prompt["case"] == "awaiting_approval"
    assert prompt["line_id"] == "B1"
    assert cli(directory_path, "inspect")["operation"] is None


def test_rejection_on_run_cannot_trigger_fixture_approval(directory_path):
    cli(directory_path, "run", "--decision", "reject", ok=False)
    assert not directory_path.exists()


def test_inspect_preserves_local_evidence_during_provider_outage(directory_path):
    from relay.graph import inspect_case
    from relay.orders import cancel, offer_line, seed_o7

    seed_o7(directory_path)
    offer = offer_line(directory_path, "legacy", "C7", "W1")
    cancel(directory_path, "legacy", "C7", offer["offer_id"])
    (directory_path / "provider.db").rename(directory_path / "offline.db")
    report = inspect_case(directory_path, "legacy", "C7")
    assert report["operation"]["status"] == "pending"
    assert report["ledger"] is None
    assert not (directory_path / "provider.db").exists()
