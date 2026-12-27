"""Warn about jumps on heavy trading without company news, and check a month later.

The rule, timing and comparison come from the registered study, so live and historical
results mean the same thing. See docs/studies/crowd-jumps.md.
"""

from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..data.daily import completed_sessions, download, fill_last_close
from ..events.crowd import (
    CROWD,
    MARKET,
    NEWS,
    PAST,
    PRIMARY,
    VOLUME,
    edges,
    events,
    groups,
    panels,
)
from ..events.edgar import Edgar, available
from ..events.files import read_rows
from ..events.study import summarize
from ..sessions import advance, market_hours
from ..version import code_sha256
from .log import Forecast, ForecastLog, Outcome, Question, Recorded

# Version 2 leaves out prices that no holder earned.
ARM, VERSION = "crowd_warning", "2"
# The average of the first study. Jumps with a filing did about as well as their peers.
WARNED, EXPLAINED = -0.0148, 0.0
# Enough for 63 usual days before a jump and a month after it.
LOOKBACK = timedelta(days=200)
MOST_MISSING = 0.05


def heavy(frames: dict[str, pd.DataFrame], last: pd.Timestamp) -> list[str]:
    """Stocks that traded far more than usual. Only these can have an event."""
    found = []
    for name, frame in frames.items():
        volume = frame["Volume"]
        if last not in volume.index or len(volume) <= PAST:
            continue
        usual = volume.loc[:last].iloc[-PAST - 1 : -1].median()
        # A little slack, because the study leaves out days with bad prices.
        if volume.loc[last] >= 0.9 * VOLUME * usual > 0:
            found.append(name)
    return found


def _settle(
    due: set[Question], data: dict[str, np.ndarray], index: pd.DatetimeIndex
) -> tuple[list[Outcome], list[str]]:
    names, done, stuck = list(data["names"]), [], []
    group = groups(data["dollars"])
    for q in sorted(due, key=lambda q: (q.as_of, q.asset)):
        day = pd.Timestamp(q.as_of)
        value = pd.Series(dtype=float)
        if q.asset in names and day in index:
            column, at = names.index(q.asset), index.get_loc(day)
            row = pd.DataFrame(
                {
                    "column": [column],
                    "at": [at],
                    "session": [day],
                    "tier": [group[at, column]],
                }
            )
            value = edges(data, row, q.horizon, Counter())
        if value.empty:
            stuck.append(f"{q.asset} {q.as_of}")
        else:
            done.append(Outcome(question=q, value=float(value.iloc[0])))
    return done, stuck


def run(
    root: Path,
    *,
    edgar: Edgar,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Safe to repeat. The companies come from companies.jsonl in this folder."""
    companies = {
        row["ticker"]: row["cik"]
        for row in read_rows(root / "companies.jsonl")
        if row["used"]
    }
    if not companies:
        raise ValueError(f"No companies in {root / 'companies.jsonl'}.")
    now = clock()
    session = completed_sessions(now.date() - timedelta(days=10), now)[-1]
    sessions = completed_sessions(session - LOOKBACK, now)
    index = pd.DatetimeIndex(sessions)
    deadline = market_hours(advance(session, 1))[0]

    log = ForecastLog(root / "forecasts.sqlite", clock=clock)
    forecasts, outcomes = log.read()
    asked = {f.body.question for f in forecasts if f.body.status == "ok"}
    pending = asked - {o.body.question for o in outcomes}
    # Most closes of the newest session can still be blank, so settle a day later.
    due = {q for q in pending if q.last_session <= sessions[-2]}

    frames = download([MARKET, *sorted(companies)], sessions)
    missing = [
        t for t in companies if t not in frames or frames[t]["Close"].isna().all()
    ]
    frames = {t: f for t, f in frames.items() if t not in missing}
    if MARKET not in frames:
        raise ValueError("No market prices.")
    active = {t: frames[t] for t in {MARKET, *heavy(frames, index[-1])}}
    fill_last_close(active, sessions)
    data = panels(frames, index)
    settled, stuck = _settle(due, data, index)
    log.add_outcomes(settled)

    problems = []
    if len(missing) > MOST_MISSING * len(companies):
        problems.append(f"{len(missing)} of {len(companies)} companies have no prices")
    unfilled = [t for t in active if not np.isfinite(frames[t].loc[index[-1], "Close"])]
    if unfilled:
        problems.append(f"{len(unfilled)} busy stocks have no closing price yet")

    table = events(data, [], index)
    jumps = table[(table["at"] == len(index) - 1) & (table["kind"] == CROWD)]
    known = {q.asset for q in asked if q.as_of == session}
    jumps = jumps[~jumps["ticker"].isin(known)]
    report = {
        "session": str(session),
        "next_open": deadline.isoformat(),
        "companies": len(companies),
        "without_prices": len(missing),
        "recorded": 0,
        "warned": [],
        "explained": [],
        "failed": 0,
        "settled": len(settled),
        "unsettled": stuck,
        "missed_deadline": now >= deadline,
        "problems": problems,
    }
    if jumps.empty or report["missed_deadline"]:
        return report

    fresh, code = [], code_sha256()
    for line in jumps.to_dict("records"):
        name, column = line["ticker"], line["column"]
        common = {
            "question": Question(
                asset=name, target="peers", horizon=PRIMARY, as_of=session
            ),
            "arm": ARM,
            "version": VERSION,
            "code_sha256": code,
            "features": {
                "move": float(data["move"][-1, column]),
                "volume": float(data["volume"][-1, column]),
                "dollars": float(data["dollars"][-1, column]),
            },
        }
        try:
            found = list(edgar.filings(companies[name], name, archive=False))
        except requests.RequestException as exc:
            reason = f"The SEC did not answer: {type(exc).__name__}"
            fresh.append(Forecast(status="failed", reason=reason, **common))
            continue
        rows = [{"ticker": name, "accepted": f.accepted} for f in found]
        kinds = events(data, rows, index)
        kind = kinds[(kinds["ticker"] == name) & (kinds["at"] == len(index) - 1)]
        warn = kind.iloc[0]["kind"] == CROWD
        # Keep the filings that explain it, so that a reader could look at them later.
        news = _news(found, sessions) if not warn else ()
        fresh.append(
            Forecast(
                status="ok",
                value=WARNED if warn else EXPLAINED,
                evidence=news,
                **common,
            )
        )
        report["warned" if warn else "explained"].append(name)
    if clock() >= deadline:
        return report | {"missed_deadline": True, "warned": [], "explained": []}
    log.add_forecasts(fresh)
    report["recorded"] = sum(f.status == "ok" for f in fresh)
    report["failed"] = sum(f.status == "failed" for f in fresh)
    return report


def _news(found: list, sessions: tuple[date, ...]) -> tuple[str, ...]:
    first = market_hours(sessions[-1 - NEWS])[1]
    last = market_hours(sessions[-1])[1]
    return tuple(f.accession for f in found if first <= available(f.accepted) <= last)


def score(
    forecasts: list[Recorded[Forecast]], outcomes: list[Recorded[Outcome]]
) -> dict[str, dict]:
    """Average result of warned and explained jumps, with a range from 30 on."""
    known = {row.body.question: row.body.value for row in outcomes}
    parts: dict[str, dict] = {"warned": {}, "explained": {}}
    for row in forecasts:
        f = row.body
        if f.arm == ARM and f.status == "ok" and f.question in known:
            name = "warned" if f.value < 0 else "explained"
            parts[name][(f.question.as_of, f.question.asset)] = known[f.question]
    result = {}
    for name, found in parts.items():
        days = pd.DatetimeIndex([day for day, _ in found])
        values = pd.Series(list(found.values()), index=days, dtype=float).sort_index()
        result[name] = summarize(values, "Q")
        if found:
            result[name]["mean_bp"] = round(1e4 * float(values.mean()), 1)
    return result
