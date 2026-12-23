"""Collect filings and measure the registered event studies."""

import argparse
import json
import random
from pathlib import Path

from . import crowd, earnings, late, prices
from .edgar import Edgar
from .files import read_rows
from .study import clock_check, collect, measure


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("collect", help="save filings with the rule's verdict")
    get.add_argument("--companies", type=int, default=500)
    commands.add_parser("sample", help="show 30 verdicts of each kind to label by hand")
    commands.add_parser("measure", help="run the departure study")
    commands.add_parser("earnings-collect", help="save earnings filing times")
    commands.add_parser("earnings-prices", help="freeze prices for those companies")
    commands.add_parser("earnings-measure", help="run the earnings study")
    again = commands.add_parser("crowd-collect", help="save the times of every 8-K")
    again.add_argument(
        "--earlier", type=Path, help="company list to leave out, for the repeat"
    )
    commands.add_parser("crowd-prices", help="freeze prices for those companies")
    commands.add_parser("crowd-measure", help="run the study of jumps without news")
    overdue = commands.add_parser("late-collect", help="save notices of late reports")
    overdue.add_argument(
        "--compare", type=Path, required=True, help="company list to compare with"
    )
    commands.add_parser("check-prices", help="list sudden changes in frozen prices")
    commands.add_parser("late-prices", help="freeze prices for those companies")
    commands.add_parser("late-measure", help="run the study of late reports")
    args = parser.parse_args()
    if args.command == "collect":
        edgar = Edgar()
        report = collect(edgar, args.root, count=args.companies)
        report["clock"] = clock_check(edgar, read_rows(args.root / "filings.jsonl"))
    elif args.command == "sample":
        rows = read_rows(args.root / "filings.jsonl")
        rng = random.Random(1)
        yes = [r for r in rows if r["departure"]]
        no = [r for r in rows if not r["departure"]]
        report = {
            name: [
                {k: r[k] for k in ("ticker", "accepted", "departure", "url")}
                for r in rng.sample(group, min(30, len(group)))
            ]
            for name, group in (("flagged", yes), ("not_flagged", no))
        }
    elif args.command == "earnings-collect":
        report = earnings.collect(Edgar(), args.root)
    elif args.command == "crowd-collect":
        report = crowd.collect(Edgar(), args.root, earlier=args.earlier)
    elif args.command == "late-collect":
        report = late.collect(Edgar(), args.root, compare=args.compare)
    elif args.command == "check-prices":
        report = prices.check(args.root)
    elif args.command == "late-prices":
        report = late.save_prices(args.root)
    elif args.command in ("earnings-prices", "crowd-prices"):
        report = earnings.save_prices(args.root)
    else:
        studies = {
            "measure": measure,
            "earnings-measure": earnings.measure,
            "crowd-measure": crowd.measure,
            "late-measure": late.measure,
        }
        report = studies[args.command](args.root)
        (args.root / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
