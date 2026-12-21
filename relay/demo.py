import argparse
import json
import os
from pathlib import Path

from relay.orders import cancel, offer_line, prepare_storage, seed_o7
from relay.provider import Provider
from relay.recovery import recover


def scripted_run(directory, scenario):
    case = scenario["id"]
    owner = scenario["session_customer"]
    if scenario["request"] != "Cancel the white keyboard only":
        raise ValueError("Unsupported scripted request")
    offer = offer_line(directory, case, owner, "W1")
    approval = scenario["approval"]
    if (approval["decision"], approval["line_id"], approval["amount_paise"]) != (
        "approve",
        offer["line_id"],
        offer["amount_paise"],
    ):
        raise ValueError("Scripted approval differs from offer")
    cancel(directory, case, owner, offer["offer_id"])

    def crash(boundary, attempt):
        if scenario["fault"] == {"boundary": boundary, "submission": attempt}:
            os._exit(73)

    return recover(directory, case, owner, Provider(directory), crash)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["seed", "run", "resume"])
    parser.add_argument("--directory", type=Path, default=Path("local/R07"))
    parser.add_argument("--case", choices=["R07"], default="R07")
    parser.add_argument("--model", choices=["scripted"], default="scripted")
    args = parser.parse_args()
    if args.command == "seed":
        seed_o7(args.directory)
        return
    if args.command == "run":
        prepare_storage(args.directory)
        cases = Path(__file__).resolve().parents[1] / "cases.jsonl"
        scenario = next(
            row
            for row in map(json.loads, cases.read_text().splitlines())
            if row["id"] == args.case
        )
        scenario.pop("expected")
        result = scripted_run(args.directory, scenario)
    else:
        result = recover(args.directory, args.case, "C7", Provider(args.directory))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
