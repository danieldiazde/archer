"""Build the table: every tradable US company, with prices and reported figures.

Prices come first, because most listed companies trade too little. The SEC is asked only
about the rest. A run that stops continues where it was. See docs/company-table.md.
"""

import csv
import json
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.daily import completed_sessions, download
from ..events.earnings import PAST, tier, usable
from ..events.edgar import Edgar
from ..events.files import append_row, read_rows
from ..events.prices import broken
from .facts import figures, load, shares, trim

EXCHANGES = ("NYSE", "Nasdaq", "CBOE")
MONTH, TWELVE = 21, 252
LOOKBACK = timedelta(days=400)
ENOUGH = 200
BATCH = 60
MOST_MISSING = 0.10
# Two years of figures, each built from up to two fiscal years.
HISTORY = timedelta(days=4 * 366)
# A company worth less than this many days of its own trading, or than this part of its
# books, has a wrong share count. Berkshire counts its rare class A shares, for example.
LEAST_DAYS, LEAST_BOOK = 4, 0.05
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
        "splits": {str(d.date()): float(x) for d, x in splits.items() if x},
    }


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


def _reports(root: Path, edgar: Edgar, companies: list[dict], as_of: date) -> None:
    path = root / "reports.jsonl"
    done = {row["cik"] for row in _lines(path)}
    for company in companies:
        if company["cik"] in done:
            continue
        page = edgar.facts(company["cik"])
        about = edgar.about(company["cik"]) if page else {}
        kept = {
            "cik": company["cik"],
            "sic": about.get("sic") or "",
            "industry": about.get("sicDescription") or "",
            "facts": trim(page, as_of - HISTORY) if page else {},
        }
        append_row(path, kept)


def build(
    root: Path,
    *,
    edgar: Edgar,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Write table.csv for the day before the last session. Safe to repeat."""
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
        found = [c for c in edgar.listings() if c["exchange"] in EXCHANGES]
        listing.write_text(json.dumps(found))
    listed = json.loads(listing.read_text())
    _prices(root, [c["ticker"] for c in listed], as_of, now)
    prices = {row["ticker"]: row for row in read_rows(root / "prices.jsonl")}
    traded = [c for c in listed if "group" in prices.get(c["ticker"], {})]
    _reports(root, edgar, traded, as_of)

    rows, left_out = [], Counter()
    for company in listed:
        price = prices.get(company["ticker"])
        if price is None:
            left_out["no prices"] += 1
        elif "problem" in price:
            left_out[price["problem"]] += 1
    by_cik = {c["cik"]: c for c in traded}
    for report in _lines(root / "reports.jsonl"):
        company = by_cik[report["cik"]]
        row, problem = _row(company, prices[company["ticker"]], report, as_of)
        if row:
            rows.append(row)
        if problem:
            left_out[problem] += 1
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
        "problems": [],
    }
    if left_out["no prices"] > MOST_MISSING * len(listed):
        report["problems"].append(f"{left_out['no prices']} companies have no prices")
    return report


def _row(
    company: dict, price: dict, report: dict, as_of: date
) -> tuple[dict | None, str]:
    facts = load(report["facts"])
    found = figures(facts, as_of)
    if found is None:
        # Funds and foreign companies file other forms.
        return None, "no current report"
    splits = {date.fromisoformat(d): x for d, x in price["splits"].items()}
    count, problem = shares(facts, as_of, splits)
    row = {key: None for key in FIELDS} | company
    row |= {key: price[key] for key in FIELDS if key in price}
    row |= {"sic": report["sic"], "industry": report["industry"]} | found
    if count:
        cap = count * price["close"]
        book = max(found["equity"] or 0.0, 0.0)
        if cap < LEAST_DAYS * price["usual_dollars"] or cap < LEAST_BOOK * book:
            problem = "share count implausible"
        else:
            row["market_cap"] = round(cap)
    return row, f"kept, {problem}" if problem else ""
