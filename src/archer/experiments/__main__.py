"""Register a study or synthetic benchmark, run it once or recall prior research."""

import argparse
import json
from pathlib import Path

from ..journal import load_object
from . import BenchmarkPlan, Plan, history, register, register_benchmark, run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("register")
    new.add_argument("plan", type=Path)
    new.add_argument("panel", type=Path)
    commands.add_parser("register-benchmark").add_argument("plan", type=Path)
    commands.add_parser("run").add_argument("experiment")
    memory = commands.add_parser("history")
    memory.add_argument("--family")
    memory.add_argument("--before")
    memory.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    try:
        if args.command in ("register", "register-benchmark"):
            raw = args.plan.read_bytes()
            load_object(raw)
            if args.command == "register":
                digest = register(args.root, Plan.model_validate_json(raw), args.panel)
            else:
                digest = register_benchmark(
                    args.root, BenchmarkPlan.model_validate_json(raw)
                )
            print(digest)
        elif args.command == "run":
            print(json.dumps(run(args.root, args.experiment), indent=2))
        else:
            print(
                json.dumps(
                    history(
                        args.root,
                        family=args.family,
                        before=args.before,
                        synthetic=args.synthetic,
                    ),
                    indent=2,
                )
            )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
