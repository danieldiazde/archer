"""Register a historical study, run it once or recall prior research."""

import argparse
import json
from pathlib import Path

from ..journal import load_object
from . import Plan, history, register, run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("register")
    new.add_argument("plan", type=Path)
    new.add_argument("panel", type=Path)
    commands.add_parser("run").add_argument("experiment")
    memory = commands.add_parser("history")
    memory.add_argument("--family")
    memory.add_argument("--before")
    args = parser.parse_args()
    try:
        if args.command == "register":
            raw = args.plan.read_bytes()
            load_object(raw)
            digest = register(args.root, Plan.model_validate_json(raw), args.panel)
            print(digest)
        elif args.command == "run":
            print(json.dumps(run(args.root, args.experiment), indent=2))
        else:
            print(
                json.dumps(
                    history(args.root, family=args.family, before=args.before), indent=2
                )
            )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
