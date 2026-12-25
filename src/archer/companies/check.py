"""Compare market values with published ones, before anything relies on a table."""

import math
from collections.abc import Collection
from dataclasses import dataclass
from statistics import median

import pandas as pd

# Fewer published values than this can miss a fault that hits many companies.
LEAST_REFERENCES = 15
# One value this far off stops the table by itself.
FAR = 5.0
# How far the whole table may be from the published values, as when the market moves.
MOST_MOVE = 1.5


@dataclass(frozen=True)
class Check:
    """What stops the table, and every company that failed, to show a person."""

    problems: list[str]
    failed: list[str]


def against(
    table: pd.DataFrame,
    reference: dict[str, float],
    *,
    may_be_empty: Collection[str] = (),
    factor: float = 1.5,
    allowed: int = 3,
) -> Check:
    """Compare market values with published ones.

    `reference` holds dollars by ticker. `may_be_empty` names known traps: no value is
    fine for them, and a value that does not match stops the table.
    """
    by_ticker = table.set_index("ticker")["market_cap"]
    if not by_ticker.index.is_unique:
        raise ValueError("A ticker is in the table twice.")
    values = pd.to_numeric(by_ticker, errors="coerce")
    for ticker, published in reference.items():
        if not (math.isfinite(published) and published > 0):
            raise ValueError(f"Bad published value for {ticker}: {published}")
    if unknown := set(may_be_empty) - reference.keys():
        raise ValueError(f"No published value for {sorted(unknown)}")
    problems, failed, unmatched = [], [], []
    plain = [t for t in reference if t not in may_be_empty]
    if len(plain) < LEAST_REFERENCES:
        problems.append(
            f"Only {len(plain)} published values, at least {LEAST_REFERENCES} are needed"
        )
    found = {t: float(values.get(t, math.nan)) for t in reference}
    ratios = {t: found[t] / v for t, v in reference.items() if not math.isnan(found[t])}
    # The market moves all values together, which is no fault of the table.
    usual = [ratios[t] for t in plain if t in ratios]
    middle = median(usual) if usual else 1.0
    if not 1 / MOST_MOVE <= middle <= MOST_MOVE:
        problems.append(f"Market values are {middle:.2f} times the published ones")
    for ticker, published in reference.items():
        trap = ticker in may_be_empty
        shown = f"published {_billions(published)}"
        if ticker not in ratios:
            if not trap:
                why = "no market value" if ticker in values.index else "not in table"
                unmatched.append(f"{ticker} ({why}, {shown})")
            continue
        ratio = ratios[ticker] / middle
        if 1 / factor <= ratio <= factor:
            continue
        line = f"{ticker} (table {_billions(found[ticker])}, {shown})"
        if trap:
            failed.append(line)
            problems.append(f"A known trap got through: {line}")
            continue
        unmatched.append(line)
        if not 1 / FAR <= ratio <= FAR:
            problems.append(f"Far off: {line}")
    if len(unmatched) > allowed:
        problems.append(f"Market values do not match: {', '.join(unmatched)}")
    return Check(problems, failed + unmatched)


def _billions(dollars: float) -> str:
    return f"{dollars / 1e9:,.2f} billion"
