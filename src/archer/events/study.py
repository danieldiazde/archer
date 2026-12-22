"""Measure returns after departures against the same stock's ordinary days.

The plan was fixed in docs/studies/ceo-departures.md before any result existed.
"""

import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.daily import completed_sessions, download, validate
from .departures import VERSION, departure
from .edgar import Edgar, Filing, available, decision_session
from .files import gather, read_rows

START = date(2015, 1, 2)
SPLIT = date(2021, 1, 1)
HORIZONS = (1, 5, 21)
PRIMARY = 5
# Buying and selling a stock and its SPY hedge, at 10 bp for the stock and 5 for SPY.
COST_BP = 30.0
QUIET = 21
REPEAT = timedelta(days=90)
MARKET = "SPY"


def collect(edgar: Edgar, root: Path, *, count: int) -> dict:
    """Save every item 5.02 filing with the rule's verdict. Safe to resume."""
    used = gather(
        edgar,
        root,
        item="5.02",
        start=START,
        count=count,
        extra=lambda f: {"rule": VERSION, "departure": departure(edgar.text(f))},
    )
    rows = read_rows(root / "filings.jsonl")
    return {
        "companies": used,
        "filings": len(rows),
        "departures": sum(r["departure"] is not None for r in rows),
    }


def events(rows: Iterable[dict], sessions: tuple[date, ...]) -> dict[str, list[date]]:
    """One decision date per departure. Ignore repeats and same-filing earnings news."""
    found: dict[str, list[tuple[datetime, date]]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: r["accepted"]):
        if row["departure"] is None or "2.02" in row["items"]:
            continue
        known = available(row["accepted"])
        day = decision_session(known, sessions)
        earlier = found[row["ticker"]]
        if day and (not earlier or known - earlier[-1][0] > REPEAT):
            earlier.append((known, day))
    return {t: [day for _, day in pairs] for t, pairs in found.items() if pairs}


def forward(frame: pd.DataFrame, horizon: int) -> pd.Series:
    """Log return from the next open to the last close, by decision session."""
    factor = frame["Adj Close"] / frame["Close"]
    opens = np.log(frame["Open"] * factor)
    return np.log(frame["Adj Close"]).shift(-horizon) - opens.shift(-1)


def excess(
    frame: pd.DataFrame, market: pd.DataFrame, days: list[date], horizon: int
) -> pd.Series:
    """Hedged return after each event, minus the stock's own average on quiet days.

    The list holds companies that are large today, so their average day was good.
    Subtracting it removes most of that hindsight.
    """
    hedged = (forward(frame, horizon) - forward(market, horizon)).dropna()
    near = np.zeros(len(frame), dtype=bool)
    for day in days:
        i = frame.index.get_indexer([pd.Timestamp(day)])[0]
        if i >= 0:
            near[max(0, i - QUIET) : i + QUIET + 1] = True
    quiet = hedged[~near[frame.index.get_indexer(hedged.index)]]
    stamps = pd.DatetimeIndex(days)
    hit = hedged.reindex(stamps.intersection(hedged.index))
    return hit - quiet.mean() if len(quiet) >= 252 else hit.iloc[:0]


def interval(
    values: pd.Series, period: str = "M", *, draws: int = 5000
) -> tuple[float, float]:
    """95% range, resampling whole periods because nearby windows overlap."""
    groups = [g.to_numpy() for _, g in values.groupby(values.index.to_period(period))]
    rng = np.random.default_rng(20261222)
    sums = np.array([g.sum() for g in groups])
    sizes = np.array([len(g) for g in groups])
    picks = rng.integers(0, len(groups), (draws, len(groups)))
    means = sums[picks].sum(axis=1) / sizes[picks].sum(axis=1)
    low, high = np.quantile(means, [0.025, 0.975])
    return float(low), float(high)


def summarize(values: pd.Series, period: str = "M") -> dict:
    result: dict = {"events": len(values)}
    if len(values) < 30:
        return result | {"note": "Too few events."}
    low, high = interval(values, period)
    return result | {
        "mean_bp": round(1e4 * float(values.mean()), 1),
        "low_bp": round(1e4 * low, 1),
        "high_bp": round(1e4 * high, 1),
        "median_bp": round(1e4 * float(values.median()), 1),
        "std_bp": round(1e4 * float(values.std()), 1),
    }


def verdict(whole: dict, early: dict, late: dict) -> str:
    """Pass only if the whole interval beats costs and both halves agree."""
    parts = (whole, early, late)
    if any("mean_bp" not in p for p in parts):
        return "inconclusive"
    for sign in (1, -1):
        edge = whole["low_bp"] if sign > 0 else -whole["high_bp"]
        if edge > COST_BP and all(sign * p["mean_bp"] > 0 for p in parts):
            return "long" if sign > 0 else "short"
    # A narrow interval inside costs is an answer. A wide one is not.
    if -COST_BP < whole["low_bp"] and whole["high_bp"] < COST_BP:
        return "no effect worth trading"
    return "inconclusive"


def measure(
    root: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> dict:
    sessions = completed_sessions(START, clock())
    found = events(read_rows(root / "filings.jsonl"), sessions)
    frames = download((MARKET, *sorted(found)), sessions)
    market = frames[MARKET]
    validate(market, sessions)
    pools: dict[int, list[pd.Series]] = {h: [] for h in HORIZONS}
    skipped: dict[str, str] = {}
    for ticker, days in sorted(found.items()):
        try:
            if ticker not in frames:
                raise ValueError("No provider data.")
            frame = frames[ticker]
            traded = frame.index[frame["Close"].notna()]
            if traded.empty:
                raise ValueError("No provider data.")
            first = pd.Timestamp(traded[0])
            # A company may have listed after the study starts. Later holes still fail.
            frame = frame.loc[first:]
            validate(frame, tuple(s for s in sessions if s >= first.date()))
        except ValueError as exc:
            skipped[ticker] = str(exc)
            continue
        for h in HORIZONS:
            pools[h].append(excess(frame, market.loc[frame.index], days, h))
    report: dict = {
        "rule": VERSION,
        "through": str(sessions[-1]),
        "companies_with_events": len(found),
        "skipped": skipped,
        "cost_bp": COST_BP,
        "horizons": {},
    }
    split = pd.Timestamp(SPLIT)
    for h, parts in pools.items():
        values = pd.concat(parts).sort_index() if parts else pd.Series(dtype=float)
        if values.empty:
            values.index = pd.DatetimeIndex([])
        report["horizons"][str(h)] = {
            "all": summarize(values),
            "before_2021": summarize(values[values.index < split]),
            "from_2021": summarize(values[values.index >= split]),
        }
    main = report["horizons"][str(PRIMARY)]
    report["verdict"] = verdict(main["all"], main["before_2021"], main["from_2021"])
    return report


def clock_check(edgar: Edgar, rows: list[dict], limit: int = 5) -> list[dict]:
    """Compare the feed's clock with the time printed in the filings."""
    checks = []
    for row in rows[:: max(1, len(rows) // limit)][:limit]:
        filing = Filing.model_validate_json(
            json.dumps({k: row[k] for k in Filing.model_fields})
        )
        gap = available(filing.accepted) - edgar.header_time(filing)
        checks.append(
            {
                "accession": filing.accession,
                "feed_ahead_hours": round(gap.total_seconds() / 3600, 2),
            }
        )
    return checks
