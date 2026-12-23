"""Build the company table."""

import argparse
import json
from pathlib import Path

from ..events.edgar import Edgar
from .table import build


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="a new folder for every table")
    args = parser.parse_args()
    report = build(args.root, edgar=Edgar())
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if report["problems"] else 0)


if __name__ == "__main__":
    main()
