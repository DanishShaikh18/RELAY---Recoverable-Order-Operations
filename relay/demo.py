import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from relay.graph import advance, inspect_case, register
from relay.orders import prepare_storage, seed_o7


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["seed", "run", "resume", "inspect"])
    parser.add_argument("--directory", type=Path, default=Path("local/R07"))
    parser.add_argument("--case", default="R07")
    parser.add_argument("--model", choices=["scripted"], default="scripted")
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--decision", choices=["approve", "reject"])
    parser.add_argument("--offer-id")
    args = parser.parse_args()
    directory = args.directory
    case = args.case
    owner = os.getenv("RELAY_CUSTOMER", "C7")
    try:
        if args.command == "seed":
            seed_o7(directory)
            return
        if args.command == "inspect":
            result = inspect_case(directory, case, owner)
        elif args.command == "run":
            if not directory.exists():
                seed_o7(directory)
            prepare_storage(directory)
            scenario = json.loads(
                (Path(__file__).resolve().parents[1] / "cases.jsonl")
                .read_text()
                .splitlines()[0]
            )
            register(directory, case, owner)
            scripted = not args.interactive and case == "R07"
            if scripted:
                print(
                    "Using scripted fixture approval for R07",
                    file=sys.stderr,
                    flush=True,
                )
            result = advance(
                directory,
                case,
                owner,
                initial={
                    "case": case,
                    "owner": owner,
                    "request": scenario["request"],
                    "fault": scenario["fault"] if scripted else {},
                },
                fixture=scenario["approval"] if scripted else None,
            )
        else:
            answer = (
                {"decision": args.decision, "offer_id": args.offer_id}
                if args.decision or args.offer_id
                else None
            )
            result = advance(directory, case, owner, answer=answer)
        print(json.dumps(result))
    except (ValueError, sqlite3.Error, OSError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
