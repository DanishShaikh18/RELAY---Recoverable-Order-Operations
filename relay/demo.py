import argparse
from pathlib import Path

from relay.orders import seed_o7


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
    parser.exit(
        2,
        "Phase 2 required: durable cancellation and provider submission are not implemented.\n",
    )


if __name__ == "__main__":
    main()
