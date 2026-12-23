"""Ask whether the companies that an arm ranked highest really did better."""

from collections import Counter
from collections.abc import Sequence

import numpy as np
import pandas as pd

from .log import Forecast, Outcome, Recorded

TOP = 0.8
# Ranking fewer companies than this says nothing.
SMALLEST = 10
# Windows overlap for a month, so months are the least that can be compared.
MONTHS = 6


def answers(
    forecasts: Sequence[Recorded[Forecast]], outcomes: Sequence[Recorded[Outcome]]
) -> pd.DataFrame:
    """One row per release with an outcome, one column per arm."""
    known = {row.body.question: row.body.value for row in outcomes}
    rows: dict = {}
    for row in forecasts:
        f = row.body
        if f.question.target == "rank" and f.question in known and f.status == "ok":
            line = rows.setdefault(
                f.question,
                {
                    "day": pd.Timestamp(f.question.as_of),
                    "outcome": known[f.question],
                    "cost": f.features["cost_bp"] / 1e4,
                },
            )
            line[f"{f.arm}@{f.version}"] = f.value
    return pd.DataFrame(list(rows.values()))


def coverage(forecasts: Sequence[Recorded[Forecast]]) -> dict[str, dict[str, int]]:
    final: dict[tuple, str] = {}
    for row in forecasts:
        f = row.body
        if f.question.target == "rank":
            key = (f"{f.arm}@{f.version}", f.question)
            if final.get(key, "failed") == "failed":
                final[key] = f.status
    result: dict[str, Counter] = {}
    for (arm, _), status in final.items():
        result.setdefault(arm, Counter())[status] += 1
    return {arm: dict(counts) for arm, counts in sorted(result.items())}


def _edges(table: pd.DataFrame, arm: str) -> pd.Series:
    """Return after costs of the arm's top fifth over every release in its group."""
    cells = table.groupby(["quarter", "cost"])
    top = table[arm] >= cells[arm].transform("quantile", TOP)
    edge = table["outcome"] - cells["outcome"].transform("mean") - table["cost"]
    return edge[top]


def _order(table: pd.DataFrame, arm: str) -> float:
    """Average rank correlation within groups, weighted by their size."""
    parts = [
        (len(g), g[arm].corr(g["outcome"], method="spearman"))
        for _, g in table.groupby(["quarter", "cost"])
    ]
    parts = [(n, c) for n, c in parts if np.isfinite(c)]
    if not parts:
        return float("nan")
    return float(np.average([c for _, c in parts], weights=[n for n, _ in parts]))


def score(table: pd.DataFrame, control: str, candidate: str) -> dict:
    """Compare two arms on the releases that both answered."""
    arms = (control, candidate)
    if any(arm not in table for arm in arms):
        return {"releases": 0}
    table = table.dropna(subset=list(arms)).copy()
    table["quarter"] = table["day"].dt.to_period("Q")
    sizes = table.groupby(["quarter", "cost"])["outcome"].transform("size")
    table = table[sizes >= SMALLEST]
    months = table["day"].dt.to_period("M")
    report: dict = {"releases": len(table), "months": int(months.nunique())}
    if table.empty:
        return report
    edges = {arm: _edges(table, arm) for arm in arms}
    for arm in arms:
        report[arm] = {
            "rank_correlation": round(_order(table, arm), 4),
            "picks": len(edges[arm]),
            "top_fifth_after_costs_bp": round(1e4 * float(edges[arm].mean()), 1),
        }
    gap = float(edges[candidate].mean() - edges[control].mean())
    report["candidate_minus_control_bp"] = round(1e4 * gap, 1)
    if report["months"] < MONTHS:
        report["note"] = f"No range before {MONTHS} months of outcomes."
        return report
    names = sorted(months.unique())
    totals = {
        arm: np.array(
            [
                (e[months[e.index] == m].sum(), (months[e.index] == m).sum())
                for m in names
            ]
        )
        for arm, e in edges.items()
    }
    draws = np.random.default_rng(20261222).integers(0, len(names), (5000, len(names)))
    sums = {arm: t[draws].sum(axis=1) for arm, t in totals.items()}
    keep = (sums[control][:, 1] > 0) & (sums[candidate][:, 1] > 0)
    means = {arm: s[keep, 0] / s[keep, 1] for arm, s in sums.items()}
    low, high = np.quantile(means[candidate] - means[control], [0.025, 0.975])
    report["range_bp"] = [round(1e4 * float(low), 1), round(1e4 * float(high), 1)]
    return report
