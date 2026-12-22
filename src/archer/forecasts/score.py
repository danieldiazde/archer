"""Score two arms on the questions that both answered."""

from collections.abc import Sequence
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from ..analytics.dm import diebold_mariano
from ..analytics.losses import mse_loss, qlike_loss
from ..sessions import advance
from .log import Forecast, Outcome, Recorded, Target

# Below this many sessions a p-value would only decorate noise.
MIN_SESSIONS = 60


@dataclass(frozen=True)
class Comparison:
    control: str
    candidate: str
    target: Target
    horizon: int
    sessions: int
    pairs: int
    control_loss: float
    candidate_loss: float
    improvement_pct: float
    p_value: float | None

    def as_dict(self) -> dict:
        return asdict(self)


def coverage(forecasts: Sequence[Recorded[Forecast]]) -> dict[str, dict[str, int]]:
    """Count answers, abstentions, unresolved failures and missed sessions by arm.

    Report this next to every score. An arm that skips hard days looks better than it is.
    """
    final: dict[tuple[str, str], str] = {}
    days: dict[str, set] = {}
    for row in forecasts:
        f = row.body
        arm = f"{f.arm}@{f.version}"
        key = (arm, f.question.model_dump_json())
        if final.get(key, "failed") == "failed":
            final[key] = f.status
        days.setdefault(arm, set()).add(f.question.as_of)
    result = {}
    for arm, seen in days.items():
        day, expected = min(seen), 1
        while day < max(seen):
            day, expected = advance(day, 1), expected + 1
        counts = {
            status: sum(k[0] == arm and v == status for k, v in final.items())
            for status in ("ok", "abstain", "failed")
        }
        result[arm] = counts | {"missed_sessions": expected - len(seen)}
    return result


def compare(
    forecasts: Sequence[Recorded[Forecast]],
    outcomes: Sequence[Recorded[Outcome]],
    *,
    control: str,
    candidate: str,
    target: Target,
    horizon: int,
) -> Comparison | None:
    """Average losses within each session first, then test across sessions.

    Assets move together, so fifty stocks on one day are not fifty observations.
    Lower loss is better. None means no question has both answers and an outcome.
    """
    known = {row.body.question: row.body.value for row in outcomes}
    answers: dict[str, dict] = {control: {}, candidate: {}}
    for row in forecasts:
        f = row.body
        arm = f"{f.arm}@{f.version}"
        q = f.question
        if arm in answers and f.value is not None and q in known:
            if (q.target, q.horizon) == (target, horizon):
                answers[arm][q] = f.value
    shared = sorted(
        answers[control].keys() & answers[candidate].keys(),
        key=lambda q: (q.as_of, q.asset),
    )
    if not shared:
        return None
    index = pd.RangeIndex(len(shared))
    realized = pd.Series([known[q] for q in shared], index, dtype=float)
    loss = qlike_loss if target == "variance" else mse_loss
    if target == "variance":
        # A flat day can have an estimated variance of zero, which QLIKE cannot score.
        realized = realized.clip(lower=1e-8)
    by_day = pd.DataFrame({"day": [q.as_of for q in shared]}, index=index)
    for arm in (control, candidate):
        values = pd.Series([answers[arm][q] for q in shared], index, dtype=float)
        by_day[arm] = loss(realized=realized, forecast=values)
    daily = by_day.groupby("day").mean()
    a, b = daily[control], daily[candidate]
    p_value = None
    if len(daily) >= max(MIN_SESSIONS, 4 * horizon) and not np.allclose(a, b):
        p_value = diebold_mariano(loss_a=b, loss_b=a, horizon=horizon).p_value
    return Comparison(
        control=control,
        candidate=candidate,
        target=target,
        horizon=horizon,
        sessions=len(daily),
        pairs=len(shared),
        control_loss=float(a.mean()),
        candidate_loss=float(b.mean()),
        improvement_pct=float(100 * (1 - b.mean() / a.mean())) if a.mean() else 0.0,
        p_value=p_value,
    )
