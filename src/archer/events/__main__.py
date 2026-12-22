"""Collect filings, draw a sample to check by hand and measure the study."""

import argparse
import json
import random
from pathlib import Path

from .edgar import Edgar
from .study import _read, clock_check, collect, measure


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("collect", help="save filings with the rule's verdict")
    get.add_argument("--companies", type=int, default=500)
    commands.add_parser("sample", help="show 30 verdicts of each kind to label by hand")
    commands.add_parser("measure", help="run the registered study")
    args = parser.parse_args()
    if args.command == "collect":
        edgar = Edgar()
        report = collect(edgar, args.root, count=args.companies)
        report["clock"] = clock_check(edgar, _read(args.root / "filings.jsonl"))
    elif args.command == "sample":
        rows = _read(args.root / "filings.jsonl")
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
    else:
        report = measure(args.root)
        (args.root / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
