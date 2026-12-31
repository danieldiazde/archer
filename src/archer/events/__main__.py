"""Collect filings and measure the registered event studies."""

import argparse
import json
import random
from pathlib import Path

from ..reader.calls import Calls
from ..reader.earnings import parse
from ..reader.errand import Errand
from ..reader.models import HAIKU_BATCH, study_limit
from . import (
    changes,
    crowd,
    earnings,
    fair,
    foreign,
    late,
    offers,
    prices,
    similar,
    unseen,
)
from .edgar import Edgar, Pace
from .files import read_rows
from .study import clock_check, collect, measure


class _SavedOnly:
    """Stands in for the provider where only saved answers may be read."""

    spec = HAIKU_BATCH

    def submit(self, requests: list[tuple[str, str, str]]) -> str:
        raise RuntimeError("Measuring never calls the provider.")

    def collect(self, batch: str) -> None:
        raise RuntimeError("Measuring never calls the provider.")

    def recent(self) -> list:
        raise RuntimeError("Measuring never calls the provider.")


def _nothing_to_save() -> None:
    raise RuntimeError("Measuring never changes the paid state.")


def _unseen(args: argparse.Namespace) -> dict:
    root, season = args.root, args.season
    if args.command == "unseen-collect":
        return unseen.collect(Edgar(), root, season=season, only=args.only)
    if args.command == "unseen-prices":
        return unseen.save_prices(root, season=season)
    if args.command == "unseen-texts":
        return unseen.save_texts(Edgar(), root, season=season)
    # Both seasons share one folder for money and batches.
    paid = args.paid or root.resolve().parent / "unseen-paid"
    errand = Errand(
        paid,
        provider=_SavedOnly(),
        calls=Calls(paid / "calls.jsonl", monthly_usd=study_limit),
        check=parse,
        save=_nothing_to_save,
    )
    return unseen.measure(root, season=season, errand=errand, spec=HAIKU_BATCH)


def _changes(args: argparse.Namespace) -> dict:
    root = args.root
    if args.command == "changes-collect":
        return changes.collect(Edgar(), root, only=args.only)
    if args.command == "changes-prices":
        return changes.save_prices(root)
    if args.command == "changes-compare":
        pace = Pace()
        return changes.compare(root, edgar=lambda: Edgar(pace=pace))
    return changes.measure(root)


def _fair(args: argparse.Namespace) -> dict:
    root = args.root
    if args.command == "fair-collect":
        return fair.collect(Edgar(), root, only=args.only)
    if args.command == "fair-prices":
        return fair.save_prices(root)
    if args.command == "fair-companies":
        return fair.describe(Edgar(), root)
    return fair.measure(root)


def _foreign(args: argparse.Namespace) -> dict:
    root = args.root
    if args.command == "foreign-collect":
        return foreign.collect(Edgar(), root, only=args.only)
    if args.command == "foreign-prices":
        return foreign.save_prices(root)
    if args.command == "foreign-companies":
        return foreign.describe(Edgar(), root)
    return foreign.measure(root)


def _similar(args: argparse.Namespace) -> dict:
    root = args.root
    if args.command == "similar-collect":
        return similar.collect(Edgar(), root, only=args.only)
    if args.command == "similar-prices":
        return similar.save_prices(root)
    if args.command == "similar-read":
        pace = Pace()
        return similar.read(root, edgar=lambda: Edgar(pace=pace))
    return similar.measure(root)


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
    commands.add_parser("offers-collect", help="save past small buyback offers")
    commands.add_parser("offers-prices", help="freeze prices for those companies")
    commands.add_parser("offers-measure", help="run the study of small offers")
    for name, text in (
        ("unseen-collect", "save earnings filings of one season"),
        ("unseen-prices", "freeze prices for those companies"),
        ("unseen-texts", "save the press releases that can be judged"),
        ("unseen-measure", "judge the saved answers, without calling the AI"),
    ):
        step = commands.add_parser(name, help=text)
        step.add_argument("--season", type=int, choices=(1, 2), required=True)
        if name == "unseen-collect":
            step.add_argument("--only", nargs="+", help="some tickers, for a check")
        if name == "unseen-measure":
            step.add_argument(
                "--paid", type=Path, help="folder of calls.jsonl and batches.jsonl"
            )
    for name, text in (
        ("changes-collect", "save the listed companies"),
        ("changes-prices", "freeze prices for those companies"),
        ("changes-compare", "compare each report with the one a year earlier"),
        ("changes-measure", "judge the study of changed reports"),
    ):
        step = commands.add_parser(name, help=text)
        if name == "changes-collect":
            step.add_argument("--only", nargs="+", help="some tickers, for a check")
    for name, text in (
        ("fair-collect", "save listed companies and their late notices"),
        ("fair-prices", "freeze prices for those companies"),
        ("fair-companies", "save the industry of each company"),
        ("fair-measure", "judge late notices against similar stocks"),
    ):
        step = commands.add_parser(name, help=text)
        if name == "fair-collect":
            step.add_argument("--only", nargs="+", help="some tickers, for a check")
    for name, text in (
        ("foreign-collect", "save the table of foreign sales and its companies"),
        ("foreign-prices", "freeze prices for those companies and for the places"),
        ("foreign-companies", "save when each report became public"),
        ("foreign-measure", "judge the study of foreign sales"),
        ("similar-collect", "save the companies of the study of similar companies"),
        ("similar-prices", "freeze their prices"),
        ("similar-read", "save how each company describes its business"),
        ("similar-measure", "draw the maps and judge the study"),
    ):
        step = commands.add_parser(name, help=text)
        if name in ("foreign-collect", "similar-collect"):
            step.add_argument("--only", nargs="+", help="some tickers, for a check")
    args = parser.parse_args()
    own = {"changes": _changes, "fair": _fair, "foreign": _foreign, "unseen": _unseen}
    own["similar"] = _similar
    if run := own.get(args.command.partition("-")[0]):
        report = run(args)
    elif args.command == "collect":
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
    elif args.command == "offers-collect":
        report = offers.collect(Edgar(), args.root)
    elif args.command == "offers-prices":
        report = offers.save_prices(args.root)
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
            "offers-measure": offers.measure,
        }
        report = studies[args.command](args.root)
        (args.root / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
