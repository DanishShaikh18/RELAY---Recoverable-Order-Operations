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
    parser.add_argument("--model", choices=["scripted", "local"], default="scripted")
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--decision", choices=["approve", "reject"])
    parser.add_argument("--offer-id")
    parser.add_argument("--request")
    parser.add_argument("--choice")
    args = parser.parse_args()
    if args.command != "resume" and any(
        v is not None for v in (args.decision, args.offer_id, args.choice)
    ):
        parser.error("Decisions and clarification choices require resume")
    if args.command != "run" and (args.request is not None or args.interactive):
        parser.error("Requests and interactive mode require run")
    if args.choice is not None and args.decision is not None:
        parser.error("Supply one clarification choice or one approval decision")
    if bool(args.decision) != bool(args.offer_id):
        parser.error("--decision and --offer-id must be supplied together")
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
            scripted = (
                not args.interactive
                and case == "R07"
                and args.model == "scripted"
                and args.request is None
            )
            if scripted:
                print(
                    "Using scripted fixture approval for R07",
                    file=sys.stderr,
                    flush=True,
                )
            register(
                directory,
                case,
                owner,
                start={
                    "model": args.model,
                    "request": args.request
                    if args.request is not None
                    else scenario["request"],
                    "fault": scenario["fault"] if scripted else {},
                },
            )
            result = advance(
                directory,
                case,
                owner,
                fixture=scenario["approval"] if scripted else None,
            )
        else:
            answer = (
                {"decision": args.decision, "offer_id": args.offer_id}
                if args.decision or args.offer_id
                else None
            )
            if args.choice:
                answer = {"choice": args.choice}
            result = advance(directory, case, owner, answer=answer)
        print(json.dumps(result))
    except (ValueError, sqlite3.Error, OSError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
