"""Record forecasts daily and compare arms as outcomes arrive."""

import argparse
import json
from pathlib import Path

from .daily import HORIZONS, run
from .log import ForecastLog
from .score import compare, coverage


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    daily = commands.add_parser("run", help="settle outcomes and record forecasts")
    daily.add_argument("--profile", default="core")
    score = commands.add_parser("score", help="compare two arms, such as har@1")
    score.add_argument("control")
    score.add_argument("candidate")
    score.add_argument("--target", choices=("variance", "return"), default="variance")
    args = parser.parse_args()
    if args.command == "run":
        report = run(args.root, profile=args.profile)
        print(json.dumps(report, indent=2))
        # A scheduler must notice an incomplete day.
        if report["failed"] or report["missed_deadline"] or report["problems"]:
            raise SystemExit(1)
        return
    path = args.root / "forecasts.sqlite"
    if not path.is_file():
        parser.error(f"No forecast log at {path}.")
    forecasts, outcomes = ForecastLog(path).read()
    results = [
        compare(
            forecasts,
            outcomes,
            control=args.control,
            candidate=args.candidate,
            target=args.target,
            horizon=h,
        )
        for h in HORIZONS
    ]
    arms = coverage(forecasts)
    unknown = {args.control, args.candidate} - set(arms)
    if unknown:
        parser.error(
            f"No such arm: {', '.join(sorted(unknown))}. Known: {sorted(arms)}"
        )
    print(
        json.dumps(
            {
                "coverage": {k: arms[k] for k in (args.control, args.candidate)},
                "comparisons": [r.as_dict() for r in results if r is not None],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
