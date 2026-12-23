"""One daily run: settle what is now known, then forecast the next sessions."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from ..data.daily import completed_sessions, download, fill_last_close, validate
from ..experiments import _engine
from ..features.implied_vol import vix_to_daily_variance
from ..investable import Universe
from ..sessions import advance, market_hours
from .arms import ARMS, History
from .log import Forecast, ForecastLog, Outcome, Question

START = date(2015, 1, 2)
HORIZONS = (1, 5, 21)
VIX = "^VIX"
CATALOG = Path("config/paper_universe.json")
# Marks a forecast whose newest close came from the closing quote.
QUOTED = "closing-quote"


def _implied(frame: pd.DataFrame | None, sessions: tuple[date, ...]) -> pd.Series:
    """Indexes have no volume, so the traded-asset checks do not apply."""
    if frame is None or frame.empty:
        raise ValueError("No VIX data.")
    levels = frame["Close"].reindex(pd.DatetimeIndex(sessions))
    if levels.isna().any():
        raise ValueError("Missing VIX sessions.")
    return vix_to_daily_variance(
        levels,
        calendar_horizon_days=30,
        trading_horizon_days=21,
        annual_calendar_days=365,
    )


def run(
    root: Path,
    *,
    profile: str = "core",
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Safe to repeat. Answers already recorded are left alone.

    A bad asset is logged as failed and does not stop the others. After the next open
    this still settles outcomes, but it never records a late forecast.
    """
    now = clock()
    session = completed_sessions(now.date() - timedelta(days=10), now)[-1]
    deadline = market_hours(advance(session, 1))[0]
    sessions = completed_sessions(START, now)
    assets = Universe.read(CATALOG).profiles[profile]
    log = ForecastLog(root / "forecasts.sqlite", clock=clock)
    forecasts, outcomes = log.read()
    # Keep settling assets that have since left the profile.
    pending = {f.body.question for f in forecasts if f.body.status == "ok"}
    pending -= {o.body.question for o in outcomes}
    due = {q for q in pending if q.last_session <= session}
    names = sorted({*assets, *(q.asset for q in due)})
    frames = download((*names, VIX), sessions)
    quoted = fill_last_close(frames, sessions)
    problems: dict[str, str] = {}
    try:
        implied = _implied(frames.get(VIX), sessions)
    except ValueError as exc:
        problems[VIX] = str(exc)
        # Only the arm that needs it will fail.
        implied = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    histories = {}
    for asset in names:
        try:
            frame = frames.get(asset)
            if frame is None or frame.empty:
                raise ValueError("No provider data.")
            validate(frame, sessions)
            histories[asset] = History.build(frame, implied)
        except ValueError as exc:
            problems[asset] = str(exc)
    settled = [
        Outcome(question=q, value=histories[q.asset].outcome(q))
        for q in sorted(due, key=lambda q: (q.as_of, q.asset, q.target, q.horizon))
        if q.asset in histories
    ]
    log.add_outcomes(settled)

    done = {
        (f.body.question, f.body.arm, f.body.version)
        for f in forecasts
        if f.body.status != "failed"
    }
    fresh = []
    code = _engine()
    for asset in assets:
        for target, arms in ARMS.items():
            for horizon in HORIZONS:
                question = Question(
                    asset=asset, target=target, horizon=horizon, as_of=session
                )
                for (arm, version), answer in arms.items():
                    if (question, arm, version) in done:
                        continue
                    value, reason = None, None
                    try:
                        if asset not in histories:
                            raise ValueError(problems[asset])
                        value = answer(histories[asset], pd.Timestamp(session), horizon)
                    except ValueError as exc:
                        reason = str(exc)
                    fresh.append(
                        Forecast(
                            question=question,
                            arm=arm,
                            version=version,
                            status="failed" if value is None else "ok",
                            value=value,
                            reason=reason,
                            features=histories[asset].latest
                            if asset in histories
                            else {},
                            evidence=(QUOTED,) if asset in quoted else (),
                            code_sha256=code,
                        )
                    )
    late = clock() >= deadline
    if fresh and not late:
        log.add_forecasts(fresh)
    return {
        "session": str(session),
        "next_open": deadline.isoformat(),
        "recorded": 0 if late else sum(f.status == "ok" for f in fresh),
        "failed": sum(f.status == "failed" for f in fresh),
        "settled": len(settled),
        "missed_deadline": bool(fresh) and late,
        "problems": problems,
        "closing_quotes": quoted,
    }
