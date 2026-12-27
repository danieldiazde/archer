"""Score all companies every four weeks, and see what they did afterwards.

Stocks can leave the market while they are held, and free price sources then forget
them. Leaving them out would make every result look better than it was. So each run notes
how every open stock has done so far, and the last note counts if a stock disappears.
"""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..companies.score import PARTS, VERSION, missing, score
from ..data.daily import completed_sessions, download
from ..events.earnings import MARKET, TIERS, usable
from ..events.prices import broken
from ..sessions import advance, market_hours
from ..version import code_sha256
from .log import Forecast, ForecastLog, Outcome, Question, Recorded

ARM = "quant_score"
HORIZON = 20
# Four weeks have 20 sessions, or fewer with holidays.
EVERY = 18
# Sessions after the end until a missing stock counts as gone.
PATIENCE = 5
# Much later, a result that never came is lost, and counted as such.
GIVE_UP = 60
MOST_MISSING = 0.05
BEST = 0.1
# Fewer rounds than this cannot show a range.
ROUNDS = 12
COST = {name: bp for name, _, bp in TIERS}


def last_session(now: datetime) -> date:
    return completed_sessions(now.date() - timedelta(days=10), now)[-1]


def due(log: ForecastLog, now: datetime) -> bool:
    """Whether four weeks have passed, and the next open has not."""
    session = last_session(now)
    if now >= market_hours(advance(session, 1))[0]:
        return False
    asked = [f.body.question.as_of for f in log.read()[0]]
    return not asked or advance(max(asked), EVERY) <= session


def record(
    root: Path,
    table: pd.DataFrame,
    *,
    session: date,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Lock the scores before the next open. The log refuses anything later."""
    scored, code = score(table), code_sha256()
    forecasts = []
    for (_, row), cik in zip(scored.iterrows(), table["cik"], strict=True):
        known = np.isfinite(row["score"])
        answer = {"value": float(row["score"])} if known else {"reason": missing(row)}
        parts = {p: float(row[p]) for p in PARTS if np.isfinite(row[p])}
        forecasts.append(
            Forecast(
                question=Question(
                    asset=row["ticker"], target="rank", horizon=HORIZON, as_of=session
                ),
                arm=ARM,
                version=VERSION,
                status="ok" if known else "abstain",
                features=parts | {"cost_bp": COST[row["group"]]},
                evidence=(f"cik:{cik}", f"sector:{row['sector']}"),
                code_sha256=code,
                **answer,
            )
        )
    ForecastLog(root / "forecasts.sqlite", clock=clock).add_forecasts(forecasts)
    best = picks({f.question.asset: f.value for f in forecasts if f.value is not None})
    return {
        "session": str(session),
        "scored": int(scored["score"].notna().sum()),
        "abstained": int(scored["score"].isna().sum()),
        "best": best,
    }


def picks(scores: dict[str, float]) -> list[str]:
    """The best tenth, best first."""
    order = sorted(scores, key=lambda name: (-scores[name], name))
    return order[: max(1, round(BEST * len(order)))] if order else []


def _held(frame: pd.DataFrame, index: pd.DatetimeIndex, at: int) -> pd.Series:
    """Return since the open after `at`, for every later session with a good price."""
    frame = frame.reindex(index)
    good = usable(frame)
    after = np.arange(len(index)) > at
    # New shares at the very first open are simply what was bought.
    odd = broken(frame) & (np.arange(len(index)) > at + 1)
    if at + 1 >= len(index) or not good[at + 1]:
        # Without dates as its index, the caller could not cut it at a date.
        return pd.Series(dtype=float, index=index[:0])
    first = frame.iloc[at + 1]
    entry = float(first["Open"] * first["Adj Close"] / first["Close"])
    # Nothing after a broken price belongs to the share that was bought.
    keep = good & after & (np.cumsum(odd) == 0)
    return frame["Adj Close"][keep] / entry - 1


def follow(
    root: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> dict:
    """Note how open stocks are doing and settle those whose four weeks are over."""
    now = clock()
    session = last_session(now)
    log = ForecastLog(root / "forecasts.sqlite", clock=clock)
    forecasts, outcomes = log.read()
    done = {o.body.question for o in outcomes}
    # Abstentions are followed too, so that the average covers every company.
    asked = {f.body.question for f in forecasts} - done
    started = {q for q in asked if q.as_of < session}
    open_ones = {
        q
        for q in started
        if q.last_session > session or advance(q.last_session, GIVE_UP) > session
    }
    report: dict = {
        "session": str(session),
        "open": len(open_ones),
        "settled": 0,
        "from_last_note": [],
        "lost": len(started - open_ones),
        "without_prices": 0,
        "problems": [],
    }
    if not open_ones:
        return report
    first = min(q.as_of for q in open_ones)
    sessions = completed_sessions(first, now)
    index = pd.DatetimeIndex(sessions)
    names = sorted({q.asset for q in open_ones})
    frames = download([MARKET, *names], sessions)
    empty = [t for t, f in frames.items() if f["Close"].isna().all()]
    for ticker in empty:
        del frames[ticker]
    report["without_prices"] = len(set(names) - frames.keys())
    if MARKET not in frames:
        report["problems"].append("No market prices.")
        return report
    # Compare with whole rounds. Near the end, a few gone stocks are all that is open.
    starts = {q.as_of for q in open_ones}
    whole = {
        f.body.question.asset for f in forecasts if f.body.question.as_of in starts
    }
    trusted = report["without_prices"] <= MOST_MISSING * len(whole)
    if not trusted:
        report["problems"].append(f"{report['without_prices']} stocks have no prices.")

    settled = []
    for start in sorted(starts):
        at = sessions.index(start)
        market = _held(frames[MARKET], index, at)
        path = root / "notes" / f"{start}.json"
        notes = json.loads(path.read_text()) if path.is_file() else {}
        for q in sorted(open_ones, key=lambda q: q.asset):
            if q.as_of != start:
                continue
            end = pd.Timestamp(q.last_session)
            own = pd.Series(dtype=float)
            if q.asset in frames:
                own = _held(frames[q.asset], index, at)[:end]
            if len(own) and str(own.index[-1].date()) >= notes.get(q.asset, [""])[0]:
                notes[q.asset] = [str(own.index[-1].date()), float(own.iloc[-1])]
            if end not in market.index or q.asset not in notes:
                continue
            if len(own) and own.index[-1] == end:
                value = float(own.iloc[-1])
            # One bad download must not declare hundreds of stocks gone. A stock that has
            # prices and only lacks its first one is not gone either.
            elif (
                trusted
                and (len(own) or q.asset not in frames)
                and advance(q.last_session, PATIENCE) <= session
            ):
                value = notes[q.asset][1]
                report["from_last_note"].append(q.asset)
            else:
                continue
            # Money from a stock that left waits in cash until the end.
            settled.append(Outcome(question=q, value=value - float(market[end])))
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(notes, sort_keys=True) + "\n")
    log.add_outcomes(settled)
    report["settled"] = len(settled)
    return report


def rounds(
    forecasts: list[Recorded[Forecast]], outcomes: list[Recorded[Outcome]]
) -> pd.DataFrame:
    """One line per round whose results are in. All returns are minus SPY."""
    known = {o.body.question: o.body.value for o in outcomes}
    asked: dict[date, list[Forecast]] = {}
    for row in forecasts:
        f = row.body
        if f.arm == ARM and f.version == VERSION:
            asked.setdefault(f.question.as_of, []).append(f)
    lines, before = [], set()
    for start, answers in sorted(asked.items()):
        scores = {f.question.asset: f.value for f in answers if f.value is not None}
        cost = {f.question.asset: f.features["cost_bp"] / 1e4 for f in answers}
        result = {
            f.question.asset: known[f.question] for f in answers if f.question in known
        }
        best = picks(scores)
        # Buying and selling is charged once, when a stock enters.
        entered = [t for t in best if t not in before]
        before = set(best)
        got = [t for t in best if t in result]
        both = [t for t in scores if t in result]
        # Wait until the round is over for nearly all companies.
        if len(result) < (1 - MOST_MISSING) * len(answers) or not got:
            continue
        order = pd.Series({t: scores[t] for t in both}).corr(
            pd.Series({t: result[t] for t in both}), method="spearman"
        )
        everyone = float(np.mean(list(result.values())))
        chosen = float(np.mean([result[t] for t in got]))
        paid = sum(cost[t] for t in entered) / len(best)
        lines.append(
            {
                "start": start,
                "companies": len(answers),
                "best": len(best),
                "unknown": len(answers) - len(result),
                "everyone": everyone,
                "chosen": chosen,
                "cost": paid,
                "against_index": chosen - paid,
                "against_everyone": chosen - paid - everyone,
                "order": float(order),
            }
        )
    return pd.DataFrame(lines)


def summary(table: pd.DataFrame) -> dict:
    """Averages per round, with a range once there are enough rounds."""
    report: dict = {"rounds": len(table)}
    if table.empty:
        return report
    draws = np.random.default_rng(20261224).integers(0, len(table), (5000, len(table)))
    for key in ("against_index", "against_everyone", "order"):
        values = table[key].to_numpy()
        report[key] = {"mean": float(values.mean())}
        if len(table) >= ROUNDS:
            low, high = np.quantile(values[draws].mean(axis=1), [0.025, 0.975])
            report[key] |= {"low": float(low), "high": float(high)}
    return report
