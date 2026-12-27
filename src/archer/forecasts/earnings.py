"""Forecast the month after each earnings release, with a rule and an AI side by side.

The rule and the timing come from the registered study, so live and historical results
mean the same thing. See docs/studies/earnings-drift.md.
"""

from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..data.daily import completed_sessions, download, fill_last_close
from ..events.earnings import (
    COMPANIES,
    MARKET,
    PRIMARY,
    STEP,
    TIERS,
    events,
    forward,
    usable,
)
from ..events.edgar import Edgar, Filing, available, decision_session
from ..events.files import append_row, gather, read_rows
from ..reader import drift
from ..reader.calls import BudgetReached, Calls, Model, NotCharged
from ..reader.earnings import Reading, read, series
from ..reader.release import clean
from ..sessions import advance, market_hours
from ..version import code_sha256
from .log import Forecast, ForecastLog, Outcome, Question

ITEM = "2.02"
# Enough for the rule's 63 earlier sessions and for a month-long outcome.
LOOKBACK = timedelta(days=190)
RULE, CHECKLIST, DIRECT, BOTH = "surprise", "ai_checklist", "ai_direct", "rule_and_ai"
COST = {name: bp for name, _, bp in TIERS}


def scan(edgar: Edgar, root: Path, session: date, count: int, step: int) -> list[str]:
    """Save new earnings filings of a fixed list of companies, once per session."""
    start = session - LOOKBACK
    listed = root / "companies.jsonl"
    if sum(r["used"] for r in read_rows(listed)) < count:
        gather(
            edgar, root, item=ITEM, start=start, count=count, step=step, archive=False
        )
    scans = root / "scans.jsonl"
    if any(r["session"] == str(session) for r in read_rows(scans)):
        return []
    path = root / "filings.jsonl"
    seen = {r["accession"] for r in read_rows(path)}
    problems = []
    for company in read_rows(listed):
        if not company["used"]:
            continue
        try:
            found = list(
                edgar.filings(company["cik"], company["ticker"], archive=False)
            )
        except requests.RequestException as exc:
            status = getattr(exc.response, "status_code", None)
            # A company can leave the SEC's list. That is not a failed scan.
            if status != 404:
                problems.append(f"{company['ticker']}: {type(exc).__name__}")
            continue
        for f in found:
            recent = f.accepted[:10] >= start.isoformat()
            if ITEM in f.items and recent and f.accession not in seen:
                append_row(path, f.model_dump(mode="json"))
    if not problems:
        append_row(scans, {"session": str(session)})
    return problems


def _filing(row: dict) -> Filing:
    keys = {k: row[k] for k in Filing.model_fields}
    return Filing(**keys | {"items": tuple(row["items"])})


def _settle(
    due: set[Question], frames: dict[str, pd.DataFrame], sessions: tuple[date, ...]
) -> tuple[list[Outcome], list[str]]:
    index = pd.DatetimeIndex(sessions)
    market = frames[MARKET].reindex(index)
    done, stuck = [], []
    for q in sorted(due, key=lambda q: (q.as_of, q.asset)):
        frame = frames.get(q.asset)
        if frame is None or q.as_of not in sessions:
            stuck.append(f"{q.asset} {q.as_of}")
            continue
        frame = frame.reindex(index)
        i = sessions.index(q.as_of)
        if not usable(frame)[i : i + q.horizon + 1].all():
            stuck.append(f"{q.asset} {q.as_of}")
            continue
        own, other = (forward(f, q.horizon).iloc[i] for f in (frame, market))
        value = float(np.expm1(own) - np.expm1(other))
        done.append(Outcome(question=q, value=value))
    return done, stuck


def _answers(
    line: dict, reading: Reading | None, problem: tuple[str, str] | None, version: str
) -> list[dict]:
    """The four forecasts for one release. The rule never depends on the AI."""
    rule = float(line["surprise"])
    result = [{"arm": RULE, "version": "1", "status": "ok", "value": rule}]
    checklist = reading.checklist if reading else None
    # Both parts lie between -1 and 1, and count equally.
    both = None
    if checklist is not None:
        both = (float(np.clip(rule, -3, 3)) / 3 + checklist) / 2
    values = {
        CHECKLIST: checklist,
        DIRECT: reading.direct if reading else None,
        BOTH: both,
    }
    status, reason = problem or ("abstain", "Too few supported answers.")
    for arm, value in values.items():
        answer = {"arm": arm, "version": version, "status": "ok", "value": value}
        if value is None:
            answer |= {"status": status, "reason": reason}
        result.append(answer)
    # One call serves all three. Count its cost once.
    result[1]["cost_usd"] = reading.cost_usd if reading else 0.0
    return result


def run(
    root: Path,
    *,
    edgar: Edgar,
    model: Model,
    calls: Calls,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    count: int = COMPANIES,
    step: int = STEP,
) -> dict:
    """Safe to repeat. Settle old forecasts, then answer for releases now due."""
    root.mkdir(parents=True, exist_ok=True)
    now = clock()
    session = completed_sessions(now.date() - timedelta(days=10), now)[-1]
    sessions = completed_sessions(session - LOOKBACK, now)
    deadline = market_hours(advance(session, 1))[0]
    problems = scan(edgar, root, session, count, step)

    log = ForecastLog(root / "forecasts.sqlite", clock=clock)
    forecasts, outcomes = log.read()
    pending = {f.body.question for f in forecasts if f.body.status == "ok"}
    pending -= {o.body.question for o in outcomes}
    ready = {q for q in pending if q.last_session <= session}

    rows = sorted(read_rows(root / "filings.jsonl"), key=lambda r: r["accepted"])
    # The market has now had the two sessions around the filing to react.
    due: dict[str, dict] = {}
    for row in rows:
        if decision_session(available(row["accepted"]), sessions) == sessions[-2]:
            due.setdefault(row["ticker"], row)
    names = sorted({MARKET, *due, *(q.asset for q in ready)})
    frames = download(names, sessions)
    quoted = fill_last_close(frames, sessions)
    if MARKET not in frames:
        raise ValueError("No market prices.")
    settled, stuck = _settle(ready, frames, sessions)
    log.add_outcomes(settled)

    table = events([r for r in rows if r["ticker"] in due], frames, sessions, Counter())
    lines = table[table["at"] == len(sessions) - 1].to_dict("records")
    version = series(model.spec)
    done = {
        (f.body.question.asset, f.body.arm, f.body.version)
        for f in forecasts
        if f.body.question.as_of == session and f.body.status != "failed"
    }
    arms = {(RULE, "1"), *((a, version) for a in (CHECKLIST, DIRECT, BOTH))}
    lines = [
        line for line in lines if any((line["ticker"], *a) not in done for a in arms)
    ]
    report = {
        "session": str(session),
        "next_open": deadline.isoformat(),
        "releases": len(due),
        "recorded": 0,
        "failed": 0,
        "abstained": 0,
        "settled": len(settled),
        "unsettled": stuck,
        "missed_deadline": bool(lines) and clock() >= deadline,
        "problems": problems,
        "closing_quotes": len(quoted),
        "series": version,
    }
    if lines and not report["missed_deadline"]:
        fresh = _forecast(root, lines, due, session, edgar, model, calls, done)
        # Slow answers must not slip past the open.
        if clock() >= deadline:
            report["missed_deadline"] = True
        else:
            log.add_forecasts(fresh)
            for key, status in (
                ("recorded", "ok"),
                ("failed", "failed"),
                ("abstained", "abstain"),
            ):
                report[key] = sum(f.status == status for f in fresh)
    report["model_check"] = drift.check(root, model, calls, clock=clock)
    report["spent_this_month_usd"] = round(calls.spent(), 4)
    return report


def _forecast(
    root: Path,
    lines: list[dict],
    due: dict[str, dict],
    session: date,
    edgar: Edgar,
    model: Model,
    calls: Calls,
    done: set[tuple[str, str, str]],
) -> list[Forecast]:
    # One request at a time to the SEC. The model can take several.
    pages: dict[str, str | None | Exception] = {}
    for line in lines:
        try:
            pages[line["ticker"]] = edgar.exhibit(_filing(due[line["ticker"]]))
        except requests.RequestException as exc:
            pages[line["ticker"]] = exc

    def answer(line: dict) -> tuple[Reading | None, tuple[str, str] | None]:
        page = pages[line["ticker"]]
        if isinstance(page, Exception):
            return None, ("failed", f"The SEC did not answer: {type(page).__name__}")
        if page is None:
            return None, ("abstain", "No press release attached.")
        published = available(due[line["ticker"]]["accepted"])
        try:
            return read(clean(page), published, model, calls), None
        except (BudgetReached, NotCharged) as exc:
            return None, ("failed", str(exc))
        except ValueError as exc:
            return None, ("abstain", str(exc)[:300])

    with ThreadPoolExecutor(drift.WORKERS) as pool:
        results = list(pool.map(answer, lines))
    code, fresh = code_sha256(), []
    kept = {r["accession"] for r in read_rows(root / "readings.jsonl")}
    for line, (reading, problem) in zip(lines, results, strict=True):
        ticker, filing = line["ticker"], due[line["ticker"]]
        if reading:
            drift.keep(root, clean(pages[ticker]), available(filing["accepted"]))
            if filing["accession"] not in kept:
                row = {"accession": filing["accession"], "ticker": ticker}
                append_row(
                    root / "readings.jsonl", row | reading.model_dump(mode="json")
                )
        for item in _answers(line, reading, problem, series(model.spec)):
            if (ticker, item["arm"], item["version"]) in done:
                continue
            fresh.append(
                Forecast(
                    question=Question(
                        asset=ticker, target="rank", horizon=PRIMARY, as_of=session
                    ),
                    features={
                        "surprise": float(line["surprise"]),
                        "cost_bp": COST[line["tier"]],
                    },
                    evidence=(filing["accession"],),
                    code_sha256=code,
                    **item,
                )
            )
    return fresh
