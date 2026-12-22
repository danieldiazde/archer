"""Freeze the research universe and run only complete paper baskets."""

import argparse
import hashlib
import math
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Self

import pandas as pd
from pydantic import StringConstraints, model_validator

from .allocation import InverseVolatility, TopTwo
from .baskets import BasketPlan, compare_baskets
from .capital import MxnAccount, capital_arguments, print_mxn
from .data.daily import completed_sessions, download, to_bars, validate
from .data.store import sha256_file, write_json_atomic, write_parquet_atomic
from .journal import load_object
from .ledger import Bar
from .strategy import Identifier, _Contract

Symbol = Annotated[str, StringConstraints(pattern=r"^[A-Z]{1,5}$")]
Profile = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


class Universe(_Contract):
    version: Identifier
    assets: dict[Symbol, Identifier]
    profiles: dict[Profile, tuple[Symbol, ...]]

    @model_validator(mode="after")
    def membership(self) -> Self:
        used: set[str] = set()
        for name, tickers in self.profiles.items():
            if not tickers or len(tickers) != len(set(tickers)):
                raise ValueError(f"Empty or duplicate membership in {name}.")
            used.update(tickers)
        if not used or used != set(self.assets):
            raise ValueError("Every candidate must have a description and a profile.")
        return self

    @classmethod
    def read(cls, path: Path) -> Self:
        raw = path.read_bytes()
        load_object(raw)
        return cls.model_validate_json(raw)


def freeze(
    universe: Universe,
    output: Path,
    *,
    start: date,
    now: datetime,
    order_usd: float = 100000,
    participation_bp: float = 100,
) -> dict[str, object]:
    """Create a new immutable-by-convention data directory. No fallback to old snapshots."""
    if (
        not 0 < participation_bp <= 10000
        or not math.isfinite(order_usd)
        or order_usd <= 0
    ):
        raise ValueError("Invalid liquidity assumptions.")
    sessions = completed_sessions(start, now)
    if len(sessions) < 253:
        raise ValueError("Need 253 completed sessions.")
    output.mkdir(parents=True, exist_ok=False)
    (output / ".gitignore").write_text("*\n", encoding="utf8")
    frames = download(tuple(universe.assets), sessions)
    statuses = {}
    for symbol, exposure in universe.assets.items():
        status = {"exposure": exposure, "eligible": False}
        statuses[symbol] = status
        frame = frames.get(symbol)
        if frame is None or frame.empty:
            status["reason"] = "No provider data."
            continue
        try:
            median = validate(frame, sessions)
        except ValueError as e:
            status["reason"] = str(e)
            continue
        path = output / f"{symbol}.parquet"
        write_parquet_atomic(frame.rename_axis("Date").reset_index(), path)
        eligible = order_usd <= median * participation_bp / 10000
        status.update(
            sha256=sha256_file(path),
            median_20d_usd=median,
            screened_capacity_usd=median * participation_bp / 10000,
            eligible=eligible,
            reason="ok" if eligible else "Order exceeds participation limit.",
        )
    profiles = {
        name: {
            "members": list(symbols),
            "blocked": [s for s in symbols if not statuses[s]["eligible"]],
        }
        for name, symbols in universe.profiles.items()
    }
    manifest = dict(
        version=universe.version,
        source="Yahoo Finance via yfinance",
        price_basis="split-adjusted OHLC with separate cash distributions",
        observed_at=now.astimezone(UTC).isoformat(),
        start=str(sessions[0]),
        through=str(sessions[-1]),
        sessions=len(sessions),
        order_usd=order_usd,
        participation_bp=participation_bp,
        config_sha256=hashlib.sha256(universe.model_dump_json().encode()).hexdigest(),
        assets=statuses,
        profiles=profiles,
    )
    write_json_atomic(manifest, output / "manifest.json")
    return manifest


def profile_bars(
    directory: Path, universe: Universe, profile: str, *, now: datetime
) -> list[Bar]:
    """Read the complete, verified profile from a fresh snapshot."""
    manifest = load_object((directory / "manifest.json").read_bytes())
    if (
        manifest["config_sha256"]
        != hashlib.sha256(universe.model_dump_json().encode()).hexdigest()
    ):
        raise ValueError("Universe changed since retrieval.")
    if profile not in universe.profiles:
        raise ValueError("Unknown profile.")
    sessions = completed_sessions(date.fromisoformat(manifest["start"]), now)
    if not sessions or str(sessions[-1]) != manifest["through"]:
        raise ValueError("Stale snapshot. Refresh first.")
    if list(universe.profiles[profile]) != manifest["profiles"][profile]["members"]:
        raise ValueError("Profile membership changed.")
    if (
        not 0 < manifest["participation_bp"] <= 10000
        or not 0 < manifest["order_usd"] < math.inf
    ):
        raise ValueError("Invalid snapshot assumptions.")
    panel = []
    for symbol in universe.profiles[profile]:
        info = manifest["assets"][symbol]
        if not info["eligible"]:
            raise ValueError(f"Blocked {symbol}: {info['reason']}")
        path = directory / f"{symbol}.parquet"
        if sha256_file(path) != info["sha256"]:
            raise ValueError(f"Snapshot changed for {symbol}.")
        frame = pd.read_parquet(path).set_index("Date")
        median = validate(frame, sessions)
        if manifest["order_usd"] > median * manifest["participation_bp"] / 10000:
            raise ValueError(f"Liquidity check failed for {symbol}.")
        panel.extend(to_bars(symbol, frame))
    return panel


def compare_profile(
    directory: Path,
    universe: Universe,
    profile: str,
    *,
    first_fill: date,
    now: datetime,
    capital: float | MxnAccount = 100000,
    cost_bp: float = 10,
) -> dict[str, dict[str, float]]:
    """Historical development run on a fixed profile. Never prune failures silently."""
    panel = profile_bars(directory, universe, profile, now=now)
    return compare_baskets(
        panel,
        directory / profile,
        first_fill=first_fill,
        capital=capital,
        cost_bp=cost_bp,
        candidates={
            "top_two": BasketPlan(TopTwo()),
            "inverse_vol": BasketPlan(InverseVolatility()),
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--config", type=Path, default=Path("config/paper_universe.json")
    )
    parser.add_argument("--start", type=date.fromisoformat, default=date(2019, 1, 2))
    parser.add_argument("--order-usd", type=float, default=100000)
    parser.add_argument("--participation-bp", type=float, default=100)
    parser.add_argument("--compare")
    parser.add_argument("--first-fill", type=date.fromisoformat)
    parser.add_argument("--cost-bp", type=float, default=10)
    capital_arguments(parser)
    args = parser.parse_args()
    if args.compare is None and args.capital is not None:
        parser.error("Capital settings require --compare.")
    universe = Universe.read(args.config)
    if (args.compare is None) != (args.first_fill is None) or (
        args.compare is not None and args.compare not in universe.profiles
    ):
        parser.error("Specify a valid --compare profile together with --first-fill.")
    freeze(
        universe,
        args.output,
        start=args.start,
        now=datetime.now(UTC),
        order_usd=args.order_usd,
        participation_bp=args.participation_bp,
    )
    manifest = load_object((args.output / "manifest.json").read_bytes())
    print(f"Through {manifest['through']} · {manifest['sessions']} sessions")
    for name, profile in manifest["profiles"].items():
        print(
            name,
            "blocked by " + ", ".join(profile["blocked"])
            if profile["blocked"]
            else "ready",
        )
    for symbol, info in manifest["assets"].items():
        if not info["eligible"]:
            print(symbol, info["reason"])
    if args.compare:
        scores = compare_profile(
            args.output,
            universe,
            args.compare,
            first_fill=args.first_fill,
            now=datetime.now(UTC),
            cost_bp=args.cost_bp,
            capital=args.capital if args.capital is not None else 100000,
        )
        if isinstance(args.capital, MxnAccount):
            print_mxn(args.capital, scores)
            return
        for key, row in scores.items():
            print(key, round(row["net_profit"], 2))
    elif not any(x["eligible"] for x in manifest["assets"].values()):
        raise SystemExit("No eligible assets.")


if __name__ == "__main__":
    main()
