"""Build the table: every tradable US company, with prices and reported figures.

Prices come first, because most listed companies trade too little. The SEC is asked only
about the rest. A run that stops continues where it was. See docs/company-table.md.
"""

import csv
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.daily import completed_sessions, download
from ..events.earnings import PAST, tier, usable
from ..events.edgar import Edgar, on_exchange
from ..events.files import append_row, read_rows
from ..events.prices import broken
from .facts import figures, load, others_own_much, public_shares, shares, trim

MONTH, TWELVE = 21, 252
# A public float can be 20 months old, and its check needs the price of that day.
LOOKBACK = timedelta(days=800)
ENOUGH = 200
BATCH = 60
MOST_MISSING = 0.10
# Two years of figures, each built from up to two fiscal years.
HISTORY = timedelta(days=4 * 366)
# A company worth less than this many days of its own trading, or than this part of its
# books, has a wrong share count. Berkshire counts its rare class A shares, for example.
LEAST_DAYS, LEAST_BOOK = 4, 0.05
# A company that moved to a new number: new number to old number and the first day of
# the new one. The history stays under the old number.
PREDECESSORS = {
    # ExxonMobil Holdings, a new Texas parent, replaced Exxon Mobil on July 1, 2026
    # (Form 8-K12B).
    2115436: (34088, date(2026, 7, 1)),
}
# Industry codes of funds. The second is shared with real companies.
COMMODITY_FUND, OTHER_FINANCE = "6221", "6199"
EXAMPLES = 40
FIELDS = (
    "ticker", "cik", "name", "exchange", "industry", "sic", "group", "close",
    "usual_dollars", "market_cap", "month_return", "year_return", "volatility",
    "period_end", "filed", "revenue", "gross_profit", "net_income", "operating_cash",
    "assets", "equity", "revenue_before", "assets_before",
)  # fmt: skip
# Without these a company cannot be compared with others.
CORE = ("market_cap", "year_return", "net_income", "assets", "equity")


def price_row(frame: pd.DataFrame, index: pd.DatetimeIndex, as_of: date) -> dict:
    """What the prices up to that day say, or why they are not used.

    Splits are kept through the newest day, because the provider restates old prices
    for them.
    """
    splits = frame.get("Stock Splits", pd.Series(dtype=float)).fillna(0.0)
    frame = frame.reindex(index)
    at = int(index.get_loc(pd.Timestamp(as_of)))
    good, odd = usable(frame), broken(frame)
    recent = slice(max(0, at - PAST + 1), at + 1)
    if at + 1 < PAST or not good[recent].all():
        return {"problem": "prices incomplete"}
    if odd[recent].any():
        return {"problem": "price broken"}
    dollars = (frame["Close"] * frame["Volume"]).to_numpy()
    usual = float(np.median(dollars[recent]))
    group = tier(usual)
    if group is None:
        return {"problem": "trades too little"}
    price = frame["Adj Close"].to_numpy()

    def gain(first: int, last: int) -> float | None:
        if first < 0 or not (good[first] and good[last]) or odd[first : at + 1].any():
            return None
        return float(price[last] / price[first] - 1)

    moves = np.diff(np.log(np.where(good, price, np.nan)))[max(0, at - TWELVE) : at]
    moves = moves[np.isfinite(moves)]
    clean = len(moves) >= ENOUGH and not odd[max(0, at - TWELVE) : at + 1].any()
    return {
        "group": group,
        "close": float(frame["Close"].iloc[at]),
        "usual_dollars": round(usual),
        "month_return": gain(at - MONTH, at),
        # The last month is left out, because it tends to reverse.
        "year_return": gain(at - TWELVE, at - MONTH),
        "volatility": float(moves.std(ddof=1)) if clean else None,
        "closes": _month_closes(frame.iloc[: at + 1][good[: at + 1]]["Close"]),
        "splits": {str(d.date()): float(x) for d, x in splits.items() if x},
    }


def _month_closes(close: pd.Series) -> dict[str, float]:
    """The last close of every calendar month."""
    last = close.groupby(close.index.to_period("M")).tail(1)
    return {str(day.date()): float(f"{price:.6g}") for day, price in last.items()}


def _prices(root: Path, tickers: list[str], as_of: date, now: datetime) -> None:
    path = root / "prices.jsonl"
    done = {row["ticker"] for row in read_rows(path)}
    sessions = completed_sessions(as_of - LOOKBACK, now)
    index = pd.DatetimeIndex(sessions)
    left = [t for t in tickers if t not in done]
    for i in range(0, len(left), BATCH):
        for ticker, frame in download(left[i : i + BATCH], sessions).items():
            # An empty answer may be a failed download, so it is asked again.
            if frame["Close"].notna().any():
                append_row(path, {"ticker": ticker} | price_row(frame, index, as_of))


def _lines(path: Path) -> Iterator[dict]:
    """One company at a time, because all of them together need much memory."""
    if path.is_file():
        with path.open(encoding="utf8") as lines:
            for line in lines:
                yield json.loads(line)


def _join_old(
    edgar: Edgar, cik: int, kept: dict[str, list[list]], since: date
) -> dict[str, list[list]]:
    """Add the figures that were filed under the company's old number."""
    if cik not in PREDECESSORS:
        return kept
    old, moved = PREDECESSORS[cik]
    page = edgar.facts(old)
    if page is None:
        raise ValueError(f"No figures under the old number {old}.")
    joined = dict(kept)
    for tag, rows in trim(page, since).items():
        # The old company can go on filing as a subsidiary, with other figures.
        earlier = [row for row in rows if row[3] < str(moved)]
        joined[tag] = earlier + kept.get(tag, [])
    return joined


def _reports(root: Path, edgar: Edgar, companies: list[dict], as_of: date) -> None:
    path = root / "reports.jsonl"
    done = {row["cik"] for row in _lines(path)}
    for company in companies:
        if company["cik"] in done:
            continue
        page = edgar.facts(company["cik"])
        about = edgar.about(company["cik"]) if page else {}
        since = as_of - HISTORY
        facts = trim(page, since) if page else {}
        kept = {
            "cik": company["cik"],
            "sic": about.get("sic") or "",
            "industry": about.get("sicDescription") or "",
            "facts": _join_old(edgar, company["cik"], facts, since),
        }
        append_row(path, kept)


def build(
    root: Path,
    *,
    edgar: Edgar,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    only: Collection[str] | None = None,
) -> dict:
    """Write table.csv for the day before the last session. Safe to repeat.

    `only` limits the build to these tickers, for a short check on a few companies.
    """
    root.mkdir(parents=True, exist_ok=True)
    now = clock()
    through = root / "as_of.txt"
    if not through.exists():
        # The newest closes can still be blank.
        last = completed_sessions(now.date() - timedelta(days=10), now)
        through.write_text(str(last[-2]))
    as_of = date.fromisoformat(through.read_text())
    listing = root / "listed.json"
    if not listing.exists():
        found = [c for c in edgar.listings() if on_exchange(c)]
        listing.write_text(json.dumps(found))
    listed = json.loads(listing.read_text())
    if only is not None:
        if unknown := set(only) - {c["ticker"] for c in listed}:
            raise ValueError(f"Not on the SEC's list: {sorted(unknown)}")
        listed = [c for c in listed if c["ticker"] in only]
    _prices(root, [c["ticker"] for c in listed], as_of, now)
    prices = {row["ticker"]: row for row in read_rows(root / "prices.jsonl")}
    traded = [c for c in listed if "group" in prices.get(c["ticker"], {})]
    _reports(root, edgar, traded, as_of)

    rows, left_out, checked = [], Counter(), Counter()
    examples = defaultdict(list)
    for company in listed:
        price = prices.get(company["ticker"])
        if price is None:
            left_out["no prices"] += 1
        elif "problem" in price:
            left_out[price["problem"]] += 1
    by_cik = {c["cik"]: c for c in traded}
    for report in _lines(root / "reports.jsonl"):
        # An earlier run in this folder may have asked about more companies.
        if report["cik"] not in by_cik:
            continue
        company = by_cik[report["cik"]]
        row, problem, by_float = _row(company, prices[company["ticker"]], report, as_of)
        if row:
            rows.append(row)
            if row["market_cap"] is not None:
                checked[by_float] += 1
        if problem:
            left_out[problem] += 1
            if problem == "fund" or problem.startswith("kept, "):
                examples[problem].append(company["ticker"])
    rows.sort(key=lambda r: r["ticker"])
    with (root / "table.csv").open("w", newline="", encoding="utf8") as out:
        writer = csv.DictWriter(out, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    late = [r["ticker"] for r in rows if r["filed"] >= str(as_of)]
    if late:
        raise ValueError(f"Figures from the future: {late[:5]}")
    report = {
        "as_of": str(as_of),
        "listed": len(listed),
        "companies": len(rows),
        "complete": sum(all(r[key] is not None for key in CORE) for r in rows),
        "by_group": dict(Counter(r["group"] for r in rows)),
        "known": {key: sum(r[key] is not None for r in rows) for key in FIELDS[9:]},
        "left_out": dict(left_out),
        "examples": {reason: found[:EXAMPLES] for reason, found in examples.items()},
        "checked_by_float": checked[True],
        "without_float": checked[False],
        # A new company number can hide a history. A person adds it to PREDECESSORS.
        "short_history": [
            r["ticker"]
            for r in rows
            if r["group"] in ("large", "middle")
            and r["assets_before"] is None
            and r["cik"] not in PREDECESSORS
        ],
        "problems": [],
    }
    if left_out["no prices"] > MOST_MISSING * len(listed):
        report["problems"].append(f"{left_out['no prices']} companies have no prices")
    return report


def is_fund(name: str, sic: str) -> bool:
    if sic == COMMODITY_FUND or re.search(r"\bETF\b", name, re.IGNORECASE):
        return True
    ends_in_fund = re.search(r"\bFund$", name.rstrip(" ."), re.IGNORECASE)
    return sic == OTHER_FINANCE and ends_in_fund is not None


def _row(
    company: dict, price: dict, report: dict, as_of: date
) -> tuple[dict | None, str, bool]:
    """The table row, why something is left out, and whether a float was at hand."""
    if is_fund(company["name"], report["sic"]):
        return None, "fund", False
    facts = load(report["facts"])
    found = figures(facts, as_of)
    if found is None:
        # Funds and foreign companies file other forms.
        return None, "no current report", False
    splits = {date.fromisoformat(d): x for d, x in price["splits"].items()}
    public = public_shares(facts, as_of, price["closes"])
    count, problem = shares(facts, as_of, splits, public)
    row = {key: None for key in FIELDS} | company
    row |= {key: price[key] for key in FIELDS if key in price}
    row |= {"sic": report["sic"], "industry": report["industry"]} | found
    cap = count * price["close"] if count else None
    if others_own_much(facts, as_of, date.fromisoformat(found["period_end"]), cap):
        problem = "others own much of it"
    elif cap:
        book = max(found["equity"] or 0.0, 0.0)
        if cap < LEAST_DAYS * price["usual_dollars"] or cap < LEAST_BOOK * book:
            problem = "share count implausible"
        else:
            row["market_cap"] = round(cap)
    return row, f"kept, {problem}" if problem else "", public is not None
