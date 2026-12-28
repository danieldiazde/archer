"""Where Archer's own forecasts were wrong: variance forecasts and the stock score."""

import math
from datetime import date

import numpy as np
import pandas as pd

from ..analytics.losses import qlike_loss
from ..companies.score import sector
from ..forecasts import stocks
from ..forecasts.log import Forecast, Outcome, Recorded
from ..sessions import advance

# Scored days before a part can be flagged.
ENOUGH = 20
# A standard error from fewer separate days than this is mostly noise itself.
APART = 10
LUCK = 0.05
WORST = 5
SESSIONS_A_YEAR = 252
# The stocks shown on each side, and the share of the lowest scores.
SHOWN = 10
LOWEST = 0.2
SECTOR_LEAST = 5
RISK_NOTE = (
    "Bias is the sum of the actual variances over the sum of the forecasts, minus 1. "
    "Above zero means that the forecasts were too low. A flag needs a bias beyond 2 "
    "standard errors. For a horizon of h sessions the error uses only days h sessions "
    f"apart, because nearer days share returns, and it needs {APART} such days. Arms and "
    "assets see the same market days, so flags often come together."
)
EARLY_NOTE = f"It is too early: no part has {ENOUGH} scored days."
PICKS_NOTE = (
    "These are the extremes of each finished round. A score with no value at all would "
    "also have them, and they have no range, so they show nothing by themselves."
)


def risk(
    forecasts: list[Recorded[Forecast]], outcomes: list[Recorded[Outcome]]
) -> dict:
    """Loss and bias of each arm's variance forecasts, and its worst misses."""
    scored = _scored(forecasts, outcomes)
    arms, assets = [], []
    if not scored.empty:
        for (arm, horizon), rows in scored.groupby(["arm", "horizon"]):
            arms.append({"arm": arm, "horizon": int(horizon)} | _part(rows))
        for (arm, horizon, asset), rows in scored.groupby(["arm", "horizon", "asset"]):
            name = {"arm": arm, "horizon": int(horizon), "asset": asset}
            assets.append(name | _part(rows))
    parts = arms + assets
    looked_at = sum(p["testable"] for p in parts)
    for part in parts:
        del part["testable"]
    early = all(p["days"] < ENOUGH for p in parts)
    return {
        "arms": arms,
        "assets": assets,
        "flagged": [p for p in parts if p["flagged"]],
        "worst": _worst(scored),
        "looked_at": looked_at,
        "by_luck": round(LUCK * looked_at, 1),
        "note": f"{EARLY_NOTE} {RISK_NOTE}" if early else RISK_NOTE,
    }


def _scored(
    forecasts: list[Recorded[Forecast]], outcomes: list[Recorded[Outcome]]
) -> pd.DataFrame:
    """One line per variance forecast whose outcome is known."""
    known = {o.body.question: o.body.value for o in outcomes}
    lines = []
    for row in forecasts:
        f = row.body
        q = f.question
        if q.target == "variance" and f.value is not None and q in known:
            lines.append(
                {
                    "arm": f"{f.arm}@{f.version}",
                    "asset": q.asset,
                    "horizon": q.horizon,
                    "day": q.as_of,
                    "last_day": q.last_session,
                    "forecast": f.value,
                    "actual": known[q],
                }
            )
    table = pd.DataFrame(lines)
    if lines:
        # A flat day can have an estimated variance of zero, which QLIKE cannot score.
        clipped = table["actual"].clip(lower=1e-8)
        table["loss"] = qlike_loss(realized=clipped, forecast=table["forecast"])
    return table


def _part(rows: pd.DataFrame) -> dict:
    daily = rows.groupby("day")[["loss", "actual", "forecast"]].mean()
    usual = daily["forecast"].mean()
    # Both sides are added up first. The average of actual / forecast would call a
    # forecast too low that only wobbles, and a logarithm would call it too high.
    bias = float(daily["actual"].mean() / usual - 1)
    apart = _apart(list(daily.index), int(rows["horizon"].iloc[0]))
    testable = len(daily) >= ENOUGH and len(apart) >= APART
    flagged = False
    if testable:
        beyond = (daily["actual"] - (1 + bias) * daily["forecast"]) / usual
        values = beyond.loc[apart]
        error = float(values.std(ddof=1)) / math.sqrt(len(values))
        flagged = abs(bias) > 2 * error
    return {
        "days": len(daily),
        "qlike": round(float(daily["loss"].mean()), 4),
        "bias": round(bias, 4),
        "flagged": flagged,
        "testable": testable,
    }


def _apart(days: list[date], horizon: int) -> list[date]:
    """Days, oldest first, that are at least one horizon from each other."""
    kept: list[date] = []
    for day in days:
        if not kept or day >= advance(kept[-1], horizon):
            kept.append(day)
    return kept


def _worst(scored: pd.DataFrame) -> list[dict]:
    """The largest losses of the arm with the most scored answers."""
    if scored.empty:
        return []
    answers = scored["arm"].value_counts()
    arm = min(answers.index, key=lambda name: (-answers[name], name))
    rows = scored[scored["arm"] == arm].sort_values(
        ["loss", "day", "asset", "horizon"], ascending=[False, True, True, True]
    )

    def percent(variance: float) -> float:
        return round(100 * math.sqrt(variance * SESSIONS_A_YEAR), 1)

    return [
        {
            "arm": arm,
            "asset": row["asset"],
            "horizon": int(row["horizon"]),
            "as_of": str(row["day"]),
            "last_day": str(row["last_day"]),
            "forecast_vol_pct": percent(row["forecast"]),
            "actual_vol_pct": percent(row["actual"]),
        }
        for row in rows.head(WORST).to_dict("records")
    ]


def picks(
    forecasts: list[Recorded[Forecast]],
    outcomes: list[Recorded[Outcome]],
    companies: dict[str, dict],
) -> dict:
    """The stock score's worst picks and best misses in each finished round."""
    known = {o.body.question: o.body.value for o in outcomes}
    found = []
    for line in stocks.rounds(forecasts, outcomes).to_dict("records"):
        start, everyone = line["start"], line["everyone"]
        answers = [
            row.body
            for row in forecasts
            if row.body.arm == stocks.ARM
            and row.body.version == stocks.VERSION
            and row.body.question.as_of == start
        ]
        scores = {f.question.asset: f.value for f in answers if f.value is not None}
        returns = {
            f.question.asset: known[f.question] for f in answers if f.question in known
        }
        order = sorted(scores, key=lambda name: (-scores[name], name))
        chosen = [t for t in stocks.picks(scores) if t in returns]
        low = order[-max(1, round(LOWEST * len(order))) :]
        low = [t for t in low if t in returns]
        worst = sorted(chosen, key=lambda t: (returns[t], t))[:SHOWN]
        best = sorted(low, key=lambda t: (-returns[t], t))[:SHOWN]

        by_sector: dict[str, list[float]] = {}
        for ticker in chosen:
            if ticker in companies:
                name = sector(companies[ticker]["sic"])
                by_sector.setdefault(name, []).append(returns[ticker] - everyone)
        found.append(
            {
                "start": str(start),
                "everyone": round(everyone, 4),
                "looked_at": len(returns),
                "worst_chosen": [
                    _stock(t, companies, scores[t], returns[t], everyone) for t in worst
                ],
                "best_low": [
                    _stock(t, companies, scores[t], returns[t], everyone) for t in best
                ],
                "sectors": [
                    {
                        "sector": name,
                        "chosen": len(values),
                        "against_everyone": round(float(np.mean(values)), 4),
                    }
                    for name, values in sorted(by_sector.items())
                    if len(values) >= SECTOR_LEAST
                ],
            }
        )
    note = PICKS_NOTE if found else "No round of the stock score is finished yet."
    return {"rounds": found, "note": note}


def _stock(
    ticker: str,
    companies: dict[str, dict],
    score: float,
    gained: float,
    everyone: float,
) -> dict:
    company = companies.get(ticker)
    return {
        "ticker": ticker,
        "sector": sector(company["sic"]) if company else None,
        "group": company["group"] if company else None,
        "score": round(score, 3),
        "return": round(gained, 4),
        "against_everyone": round(gained - everyone, 4),
    }
