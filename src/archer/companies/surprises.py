"""The stocks that moved most against similar stocks, with what was filed before.

The list only gives ideas and tests nothing. See docs/company-table.md.
"""

import argparse
import csv
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..data.daily import completed_sessions, download
from ..events import bench, crowd
from ..events.earnings import MARKET
from ..events.edgar import NEW_YORK, Edgar, available, document_url
from ..sessions import market_hours
from .score import sector
from .table import is_fund

SESSIONS, EACH = 21, 25
# Prices go back far enough for the past year of each similar stock.
HISTORY = timedelta(days=430)
MOST_MISSING = 0.10
BEFORE = timedelta(days=90)
MOST_FILINGS = 8
FORMS = (
    "8-K", "10-Q", "10-K", "NT 10-Q", "NT 10-K", "SC 13D", "SCHEDULE 13D",
    "SC TO-I", "SC TO-T", "S-1", "S-3", "S-4", "DEF 14A", "6-K", "20-F",
)  # fmt: skip
# Company pages that fail one after another mean that the SEC is down.
DOWN = 5
NOTE = "This list only gives ideas. A test must use other stocks or other years."


def find(
    table: Path,
    *,
    edgar: Edgar,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """The largest rises and falls of the last 21 sessions against similar stocks."""
    with table.open(newline="", encoding="utf8") as lines:
        companies = {row["ticker"]: row for row in csv.DictReader(lines)}
    frames, index = _prices(list(companies), clock())
    data = crowd.panels(frames, index)
    start = len(index) - SESSIONS
    moves = _moves(data, frames, index, companies, start - 1)
    if not moves:
        raise ValueError("Too few stocks to compare.")
    ranked = sorted(moves, key=lambda ticker: (-moves[ticker][0], ticker))
    lists = {"ups": ranked[:EACH], "downs": ranked[::-1][:EACH]}
    days = [day.date() for day in index[start:]]
    result = {"from": str(days[0]), "to": str(days[-1]), "companies": len(moves)}
    in_a_row = 0
    for key, tickers in lists.items():
        result[key] = []
        for ticker in tickers:
            move, plain = moves[ticker]
            day, daily = _biggest_day(frames, ticker, index, start, move > 0)
            company = companies[ticker]
            row = {
                "ticker": ticker,
                "cik": int(company["cik"]),
                "name": company["name"],
                "industry": company["industry"],
                "group": company["group"],
                "move": round(move, 4),
                "plain_move": round(plain, 4),
                "biggest_day": str(day),
                "biggest_day_move": round(daily, 4),
            }
            try:
                found = _filings(edgar, row["cik"], days[0] - BEFORE, day)
                in_a_row = 0
            except (
                requests.RequestException,
                KeyError,
                TypeError,
                ValueError,
                IndexError,
            ) as exc:
                found = {"filings": [], "insider_reports": None}
                found["note"] = f"The company page failed: {type(exc).__name__}."
                status = getattr(getattr(exc, "response", None), "status_code", None)
                in_a_row = 0 if status == 404 else in_a_row + 1
                if in_a_row >= DOWN:
                    raise RuntimeError("The SEC does not answer as expected.") from exc
            result[key].append(row | found)
    return result | {"note": NOTE}


def _prices(
    tickers: list[str], now: datetime
) -> tuple[dict[str, pd.DataFrame], pd.DatetimeIndex]:
    """Prices up to the second newest finished session, because the newest closes can
    be blank."""
    last = completed_sessions(now.date() - timedelta(days=20), now)[-2]
    sessions = tuple(
        day for day in completed_sessions(last - HISTORY, now) if day <= last
    )
    frames = {
        ticker: frame
        for ticker, frame in download(sorted({*tickers, MARKET}), sessions).items()
        if frame["Close"].notna().any()
    }
    missing = sum(ticker not in frames for ticker in tickers)
    if missing > MOST_MISSING * len(tickers) or MARKET not in frames:
        raise ValueError(f"The download failed: {missing} companies have no prices.")
    return frames, pd.DatetimeIndex(sessions)


def _moves(
    data: dict[str, np.ndarray],
    frames: dict[str, pd.DataFrame],
    index: pd.DatetimeIndex,
    companies: dict[str, dict],
    at: int,
) -> dict[str, tuple[float, float]]:
    """Per compared stock, its move against similar stocks and against the market,
    from the open after row `at`."""
    funds = [t for t, row in companies.items() if is_fund(row["name"], row["sic"])]
    sectors = {t: sector(row["sic"]) for t, row in companies.items() if row["sic"]}
    dollars = data["dollars"].copy()
    dollars[:, np.isin(data["names"], funds)] = np.nan
    plain = np.full(dollars.shape, np.nan)
    plain[at] = data[f"return_{SESSIONS}"][at]
    chosen = {"names": data["names"], "dollars": dollars, f"return_{SESSIONS}": plain}
    similar = bench.neutral(chosen, frames, index, sectors)[f"return_{SESSIONS}"]
    return {
        str(name): (float(similar[at, column]), float(plain[at, column]))
        for column, name in enumerate(data["names"])
        if name in companies and np.isfinite(similar[at, column])
    }


def _biggest_day(
    frames: dict[str, pd.DataFrame],
    ticker: str,
    index: pd.DatetimeIndex,
    start: int,
    rose: bool,
) -> tuple[date, float]:
    """The session with the largest move against the market in the direction of the
    whole move. The first session counts from its open."""

    def daily(frame: pd.DataFrame) -> pd.Series:
        frame = frame.reindex(index[start:])
        before = frame["Adj Close"].shift(1)
        first = frame.iloc[0]
        before.iloc[0] = first["Open"] * first["Adj Close"] / first["Close"]
        return frame["Adj Close"] / before - 1

    against = daily(frames[ticker]) - daily(frames[MARKET])
    day = against.idxmax() if rose else against.idxmin()
    return day.date(), float(against[day])


def _filings(edgar: Edgar, cik: int, since: date, day: date) -> dict:
    """What the company had filed by the close of that day, newest first."""
    pages = edgar.about(cik)["filings"]
    recent = pages["recent"]
    close = market_hours(day)[1]
    found, insiders, oldest = [], 0, None
    for i, form in enumerate(recent["form"]):
        accepted = available(recent["acceptanceDateTime"][i])
        filed = accepted.astimezone(NEW_YORK).date()
        oldest = filed if oldest is None else min(oldest, filed)
        if filed < since or accepted > close:
            continue
        insiders += form == "4"
        if form not in FORMS:
            continue
        items = recent["items"][i] if form == "8-K" else ""
        found.append(
            (
                accepted,
                {
                    "form": form,
                    "accepted": recent["acceptanceDateTime"][i],
                    "items": [item for item in items.split(",") if item],
                    "url": document_url(
                        cik,
                        recent["accessionNumber"][i],
                        recent["primaryDocument"][i],
                    ),
                },
            )
        )
    found.sort(key=lambda pair: pair[0], reverse=True)
    # A company that files very much has older filings on further pages.
    cut = pages.get("files") and (oldest is None or oldest > since)
    return {
        "filings": [filing for _, filing in found[:MOST_FILINGS]],
        "insider_reports": insiders,
        "note": "The recent list does not reach back far enough." if cut else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path, help="table.csv of a company table")
    parser.add_argument("out", type=Path, help="the JSON file to write")
    args = parser.parse_args()
    report = find(args.table, edgar=Edgar())
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(
        f"{report['companies']} companies compared, {report['from']} to "
        f"{report['to']}. {NOTE}"
    )


if __name__ == "__main__":
    main()
