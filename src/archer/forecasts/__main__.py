"""Record forecasts daily and compare arms as outcomes arrive."""

import argparse
import json
import os
from datetime import date
from pathlib import Path

from ..events.edgar import Edgar
from ..reader.calls import Calls
from ..reader.client import Anthropic
from ..reader.models import HAIKU, MONTHLY_USD
from . import crowd, earnings, late, offers, rank
from .daily import HORIZONS, run
from .log import ForecastLog
from .score import compare, coverage


def _table(text: str) -> tuple[date, Path]:
    """A company table and the day that it was made for, as DAY=PATH."""
    day, found, path = text.partition("=")
    if not found or not Path(path).is_file():
        raise argparse.ArgumentTypeError(f"Not DAY=PATH of a file: {text}")
    return date.fromisoformat(day), Path(path)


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
    commands.add_parser("earnings", help="read new earnings releases and rank them")
    commands.add_parser("crowd", help="warn about jumps without company news")
    commands.add_parser("offers", help="follow small buyback offers on paper")
    notices = commands.add_parser("late", help="log new notices of late reports")
    notices.add_argument(
        "--table",
        action="append",
        default=[],
        type=_table,
        help="DAY=PATH of a company table. With one, open cases are followed too",
    )
    ranks = commands.add_parser("rank", help="compare two arms on earnings releases")
    ranks.add_argument("control")
    ranks.add_argument("candidate")
    args = parser.parse_args()
    if args.command == "earnings":
        report = earnings.run(
            args.root,
            edgar=Edgar(),
            model=Anthropic(HAIKU, os.environ.get("ANTHROPIC_API_KEY", "")),
            calls=Calls(args.root / "calls.jsonl", monthly_usd=MONTHLY_USD),
        )
        print(json.dumps(report, indent=2))
        if report["failed"] or report["missed_deadline"] or report["problems"]:
            raise SystemExit(1)
        return
    if args.command == "offers":
        report = offers.run(args.root, edgar=Edgar())
        print(json.dumps(report, indent=2))
        if report["problems"]:
            raise SystemExit(1)
        return
    if args.command == "late":
        report = late.record(args.root, edgar=Edgar())
        print(json.dumps(report, indent=2))
        problems = report["problems"] or report["missed_deadline"]
        if args.table:
            report = late.follow(args.root, tables=dict(args.table))
            print(json.dumps(report, indent=2))
            problems = problems or report["problems"]
        if problems:
            raise SystemExit(1)
        return
    if args.command in ("run", "crowd"):
        if args.command == "run":
            report = run(args.root, profile=args.profile)
        else:
            report = crowd.run(args.root, edgar=Edgar())
        print(json.dumps(report, indent=2))
        # A scheduler must notice an incomplete day.
        if report["failed"] or report["missed_deadline"] or report["problems"]:
            raise SystemExit(1)
        return
    path = args.root / "forecasts.sqlite"
    if not path.is_file():
        parser.error(f"No forecast log at {path}.")
    forecasts, outcomes = ForecastLog(path).read()
    if args.command == "rank":
        report = {
            "coverage": rank.coverage(forecasts),
            "comparison": rank.score(
                rank.answers(forecasts, outcomes), args.control, args.candidate
            ),
        }
        print(json.dumps(report, indent=2))
        return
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
