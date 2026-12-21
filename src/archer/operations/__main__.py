"""Run a collection, check its freshness or export a private offline inspector."""

import argparse
import json
from datetime import UTC, date, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from ..investable import Universe
from .monitor import inspect, refresh
from .replay import timeline


def render(
    output: Path,
    status: dict[str, Any],
    basket: Path | None = None,
    *,
    demo: bool = False,
) -> None:
    template = files(__package__).joinpath("inspector.html").read_text(encoding="utf8")
    data = dict(status=status, replay=timeline(basket) if basket else None, demo=demo)
    payload = json.dumps(data, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with output.open("x", encoding="utf8") as f:
        f.write(template.replace("__ARCHER_DATA__", payload))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["collect", "status", "export"])
    parser.add_argument("--root", type=Path, default=Path("runs/operations"))
    parser.add_argument(
        "--config", type=Path, default=Path("config/paper_universe.json")
    )
    parser.add_argument("--source", choices=["massive", "alpaca"], required=True)
    parser.add_argument("--session", type=date.fromisoformat)
    parser.add_argument("--basket", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.session and args.action != "collect":
        parser.error("--session applies only to collect")
    if args.action == "export" and not args.output:
        parser.error("export requires --output")
    if args.action != "export" and (args.output or args.basket):
        parser.error("--output and --basket apply only to export")
    universe = Universe.read(args.config)
    if args.action == "collect":
        run = refresh(args.root, args.source, universe, session=args.session)
        print(json.dumps({k: v for k, v in run.items() if k != "bars"}))
    else:
        run = inspect(args.root, args.source, universe, datetime.now(UTC))
        if args.action == "export":
            render(args.output, run, args.basket)
            return
        print(
            json.dumps(
                {k: v for k, v in run.items() if k not in ("current", "history")}
                | {
                    "error": (run["current"] or {}).get("error"),
                    "missing": (run["current"] or {}).get("missing"),
                }
            )
        )
    if run["state"] != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
