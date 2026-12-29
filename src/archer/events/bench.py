"""Judge every new idea about stocks with the same measurement and the same rules.

The rules are explained in docs/bench.md. The finished studies keep their own code.
"""

from collections import Counter
from dataclasses import dataclass
from math import ceil, sqrt
from typing import Literal

import numpy as np
import pandas as pd

from .crowd import PEERS, groups
from .earnings import HORIZONS, PAST, SMALL_EDGE_BP, TIERS, usable
from .prices import broken

KINDS = ("ranking", "buy", "avoid")
# A ranking cell with fewer events has no meaningful best and worst part.
CELL_LEAST = 10
ORDER_LEAST = 5
STRETCHES_LEAST = 8
LUCK = 0.025
# Holding periods of nearby weeks share days. A resampled stretch spans this many.
HOLDINGS = 2
# Numbers held at once while drawing. It keeps memory below about 1 GB.
CHUNK = 4_000_000
# Standard errors between zero and an edge that shows 80% of the time.
VISIBLE = 2.8
# Registered attempts so far: the rows of the table in
# docs/decisions/0015-stopping-rule.md. A test keeps both equal.
ATTEMPTS = 15
# Two draws that differ only by rounding count as equally good.
EQUAL = 1e-12
# The past year without its last month, and the last month, in sessions.
YEAR, MONTH = 252, 21
# A day's comparison needs this many stocks, and this many for each fitted number.
STOCKS_LEAST, PER_NUMBER = 200, 10
INDUSTRY_LEAST = 10


@dataclass(frozen=True)
class Plan:
    """Everything that is fixed before looking at a result."""

    kind: Literal["ranking", "buy", "avoid"]
    horizon: int = 21  # sessions held, one of crowd.panels' horizons
    part: float = 0.2  # ranking only: the best and the worst fifth
    # Ranking only: scores are ranked within one trading group and calendar period.
    cell: str = "Q"
    block: str = "W"  # sessions that are resampled and shuffled together
    small_bp: float = SMALL_EDGE_BP  # an edge below this is not worth having
    least: int = 100  # fewer usable events than this decide nothing
    # Blocks in one resampled stretch. None spans two holding periods.
    stretch: int | None = None
    # How often luck may do as well. Several signs that are judged together share it.
    luck: float = LUCK
    # Without costs, the question is what a signal knows. Such a pass earns nothing.
    charged: bool = True


def judge(
    signals: pd.DataFrame,
    data: dict[str, np.ndarray],
    index: pd.DatetimeIndex,
    plan: Plan,
    *,
    draws: int = 5000,
    seed: int = 20261224,
) -> dict:
    """Measure the signals and say whether the idea passes, fails or stays open.

    `at` is the row of `index` of the last close known at the decision.
    """
    _check(signals, data, index, plan, draws)
    dropped: Counter = Counter()
    table = _measure(signals, data, index, plan, dropped)
    blocks = index.to_period(plan.block)
    table["block"] = blocks.asi8[table["at"]]
    # Counted with the empty ones, because weekends are blocks of days too.
    spanned = int(blocks.asi8[-1] - blocks.asi8[0]) + 1
    covering = max(1, ceil(HOLDINGS * plan.horizon * spanned / len(index)))
    stretch = plan.stretch or covering
    table["stretch"] = (table["block"] - blocks.asi8[:1]) // stretch
    ranking = plan.kind == "ranking"
    if ranking:
        table = _rank(table, index, plan, dropped)
    sides = _sides(table, plan.kind)
    rng = np.random.default_rng([seed, 0])
    main, low, high = _estimate(table, sides, draws, rng, plan.luck)
    luck = None
    if len(table):
        rng = np.random.default_rng([seed, 1])
        luck = (
            _shuffled(table, draws, rng)
            if ranking
            else _replaced(table, data, plan, draws, rng)
        )
    values = table["value"]
    if ranking:
        values = values[table["favorite"] >= 0.5]
    stretches = table["stretch"].nunique()
    if len(table) < plan.least or stretches < STRETCHES_LEAST:
        verdict = "too few events"
    # A small edge is not worth having even when it is sure, so failing comes first.
    elif 1e4 * high < plan.small_bp:
        verdict = "fail"
    elif low > 0 and luck <= plan.luck:
        verdict = "pass"
    else:
        verdict = "inconclusive"
    report = {
        "events": len(table),
        "blocks": int(table["block"].nunique()),
        "stretches": int(stretches),
        # Shorter stretches share holding days, so they cannot show luck in the time.
        "range_covers": "companies and time" if stretch >= covering else "companies",
        "dropped": dict(dropped),
        "main_bp": _bp(main),
        "low_bp": _bp(low),
        "high_bp": _bp(high),
        "luck": None if luck is None else round(luck, 4),
        "median_bp": _bp(values.median()),
        "std_bp": _bp(table["value"].std()),
        "verdict": verdict,
        "by_group": _by_group(table, plan, draws, seed),
    }
    if not plan.charged:
        report["before_costs"] = True
    if ranking:
        least = table["least"]
        report["favorites_bp"] = _bp(_mean(*sides[0]))
        report["least_liked_bp"] = _bp(_mean(least, least * table["value"]))
        report["order"] = _order(table)
    return report


def values(
    signals: pd.DataFrame,
    data: dict[str, np.ndarray],
    index: pd.DatetimeIndex,
    plan: Plan,
) -> pd.DataFrame:
    """For each usable event, its `ticker`, `at` and `value`: the return over the
    other stocks of its group that `judge` averages, before costs. A ranking also
    drops events in thin cells, which stay here."""
    _check(signals, data, index, plan, 1)
    table = _measure(signals, data, index, plan, Counter())
    return pd.DataFrame(
        {
            "ticker": data["names"][table["column"].to_numpy()],
            "at": table["at"],
            "value": table["value"],
        }
    )


def neutral(
    data: dict[str, np.ndarray],
    frames: dict[str, pd.DataFrame],
    index: pd.DatetimeIndex,
    sectors: dict[str, str] | None = None,
) -> dict[str, np.ndarray]:
    """The same data, with each return replaced by what the stock earned beyond similar
    stocks. A day with too few stocks to compare gives unknown returns."""
    tier = groups(data["dollars"])
    if tier.shape != (len(index), len(data["names"])):
        raise ValueError("The data does not fit the index and the names.")
    places = _places(_measures(data, frames, index), tier >= 0)
    industry = None
    if sectors is not None:
        industry = pd.factorize(pd.Series(data["names"]).map(sectors))[0]
    result = dict(data)
    for horizon in HORIZONS:
        if (key := f"return_{horizon}") not in data:
            continue
        returns = data[key]
        left = np.full(returns.shape, np.nan)
        known = np.isfinite(returns) & (tier >= 0)
        for at in np.flatnonzero(known.sum(axis=1) >= STOCKS_LEAST):
            stocks = np.flatnonzero(known[at])
            parts = [_constants(tier[at, stocks]), places[at, stocks]]
            if industry is not None:
                parts.insert(1, _industries(industry[stocks]))
            design = np.column_stack(parts)
            target = returns[at, stocks]
            fitted, _, numbers, _ = np.linalg.lstsq(design, target)
            if len(stocks) >= PER_NUMBER * numbers:
                left[at, stocks] = target - design @ fitted
                if industry is not None:
                    rest = _rest(industry[stocks])
                    # A constant fitted to a few stocks takes away their own return.
                    if rest.sum() < INDUSTRY_LEAST:
                        left[at, stocks[rest]] = np.nan
        result[key] = left
    return result


def smallest_visible(events: int, std_bp: float, plan: Plan) -> float:
    """The edge in basis points that this many independent events would show 80% of
    the time."""
    if events <= 0 or not std_bp >= 0:
        raise ValueError("Need events and a spread that is not negative.")
    if plan.kind == "ranking":
        return VISIBLE * std_bp * sqrt(2 / (plan.part * events))
    return VISIBLE * std_bp / sqrt(events)


def lucky_chance(tries: int, luck: float = LUCK) -> float:
    """The chance that at least one of several worthless ideas passes once."""
    if tries < 0 or not 0 <= luck <= 1:
        raise ValueError("Need a count of tries and a chance between 0 and 1.")
    return 1 - (1 - luck) ** tries


def _check(
    signals: pd.DataFrame,
    data: dict[str, np.ndarray],
    index: pd.DatetimeIndex,
    plan: Plan,
    draws: int,
) -> None:
    if plan.kind not in KINDS:
        raise ValueError(f"Unknown kind: {plan.kind!r}.")
    if plan.horizon not in HORIZONS or f"return_{plan.horizon}" not in data:
        raise ValueError(f"Unknown horizon: {plan.horizon}.")
    if not 0 < plan.part <= 0.5:
        raise ValueError(f"part must be above 0 and at most 0.5, not {plan.part}.")
    if plan.stretch is not None and not (
        isinstance(plan.stretch, int) and plan.stretch >= 1
    ):
        raise ValueError(f"stretch must be a whole number of blocks: {plan.stretch}.")
    if not 0 < plan.luck <= LUCK:
        raise ValueError(f"luck must be above 0 and at most {LUCK}, not {plan.luck}.")
    if draws < 1:
        raise ValueError("Need at least one draw.")
    if not (index.is_monotonic_increasing and index.is_unique):
        raise ValueError("The index must be in order, without repeats.")
    if data["dollars"].shape != (len(index), len(data["names"])):
        raise ValueError("The data does not fit the index and the names.")
    needed = ["ticker", "at"] + (["score"] if plan.kind == "ranking" else [])
    if missing := [name for name in needed if name not in signals]:
        raise ValueError(f"Signals lack the columns {missing}.")
    if signals.empty:
        return
    if signals["ticker"].isna().any():
        raise ValueError("Every signal needs a ticker.")
    at = signals["at"]
    if not pd.api.types.is_integer_dtype(at) or at.isna().any():
        raise ValueError("at must be a whole row number of the index.")
    if at.min() < 0 or at.max() >= len(index):
        raise ValueError("at is outside the index.")
    if signals.duplicated(["ticker", "at"]).any():
        raise ValueError("Duplicate pair of ticker and at.")
    if plan.kind == "ranking":
        score = signals["score"].to_numpy(dtype=float, na_value=np.nan)
        if not np.isfinite(score).all():
            raise ValueError("Every score must be a finite number.")


def _measures(
    data: dict[str, np.ndarray],
    frames: dict[str, pd.DataFrame],
    index: pd.DatetimeIndex,
) -> np.ndarray:
    """Four numbers per session and stock, each known at that session's close: the past
    year without the last month, the last month, the volatility and the usual trading."""
    if missing := sorted(set(data["names"]) - frames.keys()):
        raise ValueError(f"No prices for {missing[:5]}.")
    prices, breaks = {}, {}
    for name in data["names"]:
        frame = frames[name].reindex(index)
        bad = broken(frame)
        prices[name] = np.log(frame["Adj Close"].where(usable(frame) & ~bad))
        breaks[name] = pd.Series(bad, index=index)
    price, breaks = pd.DataFrame(prices), pd.DataFrame(breaks).cumsum()

    def gain(since: int, until: int) -> pd.DataFrame:
        # A return across a broken price is unknown.
        whole = breaks.shift(until).eq(breaks.shift(since))
        return (price.shift(until) - price.shift(since)).where(whole)

    measures = (
        gain(YEAR, MONTH),
        gain(MONTH, 0),
        price.diff().rolling(PAST).std(),
    )
    return np.stack([m.to_numpy() for m in measures] + [data["dollars"]], axis=2)


def _places(measures: np.ndarray, members: np.ndarray) -> np.ndarray:
    """Each measure as its place from -0.5 to 0.5 among the day's stocks in a group.

    A missing measure counts as 0, the middle.
    """
    result = np.zeros(measures.shape)
    for number in range(measures.shape[2]):
        table = pd.DataFrame(np.where(members, measures[:, :, number], np.nan))
        ranks = table.rank(axis=1)
        steps = (table.count(axis=1) - 1).replace(0, np.nan)
        result[:, :, number] = ranks.sub(1).div(steps, axis=0).sub(0.5).fillna(0.0)
    return result


def _constants(labels: np.ndarray) -> np.ndarray:
    """One column per label that occurs, 1 for its members."""
    found, place = np.unique(labels, return_inverse=True)
    return np.eye(len(found))[place]


def _rest(codes: np.ndarray) -> np.ndarray:
    """Which stocks belong to a small or unknown industry."""
    size = np.bincount(codes + 1)
    return (codes < 0) | (size[codes + 1] < INDUSTRY_LEAST)


def _industries(codes: np.ndarray) -> np.ndarray:
    """Constants per industry. Small and unknown industries share one."""
    return _constants(np.where(_rest(codes), -1, codes))


def _pools(data: dict, horizon: int) -> tuple[np.ndarray, np.ndarray]:
    """Each stock's return, and its trading group where the return is known."""
    returns = data[f"return_{horizon}"]
    return returns, np.where(np.isfinite(returns), groups(data["dollars"]), -1)


def _measure(
    signals: pd.DataFrame,
    data: dict[str, np.ndarray],
    index: pd.DatetimeIndex,
    plan: Plan,
    dropped: Counter,
) -> pd.DataFrame:
    """One line per usable event: its return over the other stocks of its group."""
    returns, pool = _pools(data, plan.horizon)
    column = pd.Index(data["names"]).get_indexer(signals["ticker"])
    at = signals["at"].to_numpy(dtype=np.int64)
    # The order of the rows given must not change which events a draw picks.
    order = np.lexsort((column, at))
    column, at = column[order], at[order]
    tier = np.where(column >= 0, groups(data["dollars"])[at, column], -1)
    own = np.where(column >= 0, returns[at, column], np.nan)

    total = np.zeros((len(index), len(TIERS)))
    count = np.zeros((len(index), len(TIERS)), dtype=np.int64)
    for number in range(len(TIERS)):
        member = pool == number
        total[:, number] = np.where(member, returns, 0.0).sum(axis=1)
        count[:, number] = member.sum(axis=1)
    peers = count[at, tier] - 1

    reasons = {
        "no prices": column < 0,
        "no trading group": tier < 0,
        f"no complete {plan.horizon}-session return": ~np.isfinite(own),
        "too few other stocks": peers < PEERS,
    }
    kept = np.ones(len(at), dtype=bool)
    for reason, hit in reasons.items():
        if lost := int((kept & hit).sum()):
            dropped[reason] += lost
        kept &= ~hit

    at, column, tier, own, peers = (x[kept] for x in (at, column, tier, own, peers))
    costs = np.array([bp / 1e4 if plan.charged else 0.0 for _, _, bp in TIERS])
    table = pd.DataFrame(
        {
            "at": at,
            "column": column,
            "tier": tier,
            "value": own - (total[at, tier] - own) / peers,
            "cost": costs[tier],
        }
    )
    if plan.kind == "ranking":
        table["score"] = signals["score"].to_numpy(dtype=float)[order][kept]
    return table


def _rank(
    table: pd.DataFrame, index: pd.DatetimeIndex, plan: Plan, dropped: Counter
) -> pd.DataFrame:
    """Give each event its weight among the favorites and among the least liked."""
    period = index.to_period(plan.cell).asi8[table["at"]]
    table = table.assign(period=period)
    size = table.groupby(["tier", "period"])["value"].transform("size")
    if lost := int((size < CELL_LEAST).sum()):
        dropped[f"fewer than {CELL_LEAST} events in its group and period"] += lost
    table = table[size >= CELL_LEAST].reset_index(drop=True)
    cells = table.groupby(["tier", "period"])["score"]
    n = cells.transform("size").to_numpy(dtype=float)
    # Tied events cover the places first + 1 to last, counted from the worst.
    first = cells.rank(method="min").to_numpy() - 1
    last = cells.rank(method="max").to_numpy()
    places = plan.part * n
    return table.assign(
        favorite=np.clip(last - np.maximum(first, n - places), 0, None)
        / (last - first),
        least=np.clip(np.minimum(last, places) - first, 0, None) / (last - first),
    )


def _sides(table: pd.DataFrame, kind: str) -> list[tuple[pd.Series, pd.Series]]:
    """The main number is the sum of one or two weighted means, each given here as
    the weights and the weighted numbers."""
    value, cost = table["value"], table["cost"]
    if kind == "ranking":
        best, worst = table["favorite"], table["least"]
        return [(best, best * (value - cost)), (worst, -worst * (value + cost))]
    one = pd.Series(1.0, index=table.index)
    return [(one, value - cost if kind == "buy" else -value)]


def _mean(weights: pd.Series, weighted: pd.Series) -> float:
    total = weights.sum()
    return float(weighted.sum() / total) if total else np.nan


def _estimate(
    table: pd.DataFrame,
    sides: list[tuple[pd.Series, pd.Series]],
    draws: int,
    rng: np.random.Generator,
    luck: float,
) -> tuple[float, float, float]:
    """The main number and its range, resampling whole stretches of blocks. The range
    leaves out the share `luck` at each end, so it usually holds 95%."""
    main = sum(_mean(*side) for side in sides) if len(table) else np.nan
    place, found = pd.factorize(table["stretch"])
    if len(found) < 2:
        return main, np.nan, np.nan
    share = np.full(len(found), 1 / len(found))
    picked = rng.multinomial(len(found), share, size=draws).astype(float)
    means = np.zeros(draws)
    with np.errstate(invalid="ignore", divide="ignore"):
        for weights, weighted in sides:
            top = np.bincount(place, weighted, len(found))
            bottom = np.bincount(place, weights, len(found))
            means += (picked @ top) / (picked @ bottom)
    # A draw with nothing on one side says nothing about the difference.
    low, high = np.nanquantile(means, [luck, 1 - luck])
    return main, float(low), float(high)


def _shuffled(table: pd.DataFrame, draws: int, rng: np.random.Generator) -> float:
    """How often weights shuffled within a group and block give as large a spread."""
    mixed = table.groupby(["tier", "block"]).ngroup().to_numpy()
    order = np.argsort(mixed, kind="stable")
    mixed = mixed[order]
    value = table["value"].to_numpy()[order]
    best, worst = (table[side].to_numpy()[order] for side in ("favorite", "least"))
    lean = best / best.sum() - worst / worst.sum()
    paid = (best / best.sum() + worst / worst.sum()) @ table["cost"].to_numpy()[order]
    # Shuffled weights trade for free, so chance must beat what is left after costs.
    seen = lean @ value - paid
    good, size = 0, max(1, CHUNK // len(value))
    for start in range(0, draws, size):
        rows = min(size, draws - start)
        moved = np.argsort(mixed + rng.random((rows, len(value))), axis=1)
        good += int((lean[moved] @ value >= seen - EQUAL).sum())
    return (1 + good) / (1 + draws)


def _replaced(
    table: pd.DataFrame,
    data: dict[str, np.ndarray],
    plan: Plan,
    draws: int,
    rng: np.random.Generator,
) -> float:
    """How often random other stocks of the same groups and sessions do as well."""
    returns, pool = _pools(data, plan.horizon)
    at, column, tier = (table[k].to_numpy() for k in ("at", "column", "tier"))
    # All members of all pools, ordered by session, then group, then stock.
    rows, stocks = np.nonzero(pool >= 0)
    keys = rows * len(TIERS) + pool[rows, stocks]
    by_pool = np.argsort(keys, kind="stable")
    keys, members = keys[by_pool], returns[rows, stocks][by_pool]
    place = keys * returns.shape[1] + stocks[by_pool]

    wanted = at * len(TIERS) + tier
    start = np.searchsorted(keys, wanted)
    size = np.searchsorted(keys, wanted, side="right") - start
    own = np.searchsorted(place, wanted * returns.shape[1] + column) - start
    total = np.add.reduceat(members, np.unique(keys, return_index=True)[1])
    total = total[np.searchsorted(np.unique(keys), wanted)]

    sign = 1.0 if plan.kind == "buy" else -1.0
    paid = table["cost"].mean() if plan.kind == "buy" else 0.0
    seen = sign * table["value"].mean() - paid
    good, chunk = 0, max(1, CHUNK // len(table))
    for first in range(0, draws, chunk):
        shape = (min(chunk, draws - first), len(table))
        pick = (rng.random(shape) * (size - 1)).astype(np.int64)
        # Step over the event's own stock.
        pick += pick >= own
        value = (members[start + pick] * size - total) / (size - 1)
        good += int((sign * value.mean(axis=1) >= seen - EQUAL).sum())
    return (1 + good) / (1 + draws)


def _by_group(table: pd.DataFrame, plan: Plan, draws: int, seed: int) -> dict:
    result = {}
    for number, (name, _, _) in enumerate(TIERS):
        part = table[table["tier"] == number]
        rng = np.random.default_rng([seed, 2 + number])
        main, low, high = _estimate(
            part, _sides(part, plan.kind), draws, rng, plan.luck
        )
        line = {"events": len(part), "main_bp": _bp(main)}
        if len(part) >= plan.least:
            line |= {"low_bp": _bp(low), "high_bp": _bp(high)}
        result[name] = line
    return result


def _order(table: pd.DataFrame) -> float | None:
    """Average rank correlation of score and value within a group and block."""
    keys = [table["tier"], table["block"]]
    ranks = table[["score", "value"]].groupby(keys).rank()
    ranks -= ranks.groupby(keys).transform("mean")
    x, y = ranks["score"], ranks["value"]
    sums = pd.DataFrame({"xy": x * y, "xx": x * x, "yy": y * y, "n": 1})
    sums = sums.groupby(keys).sum()
    sums = sums[(sums["n"] >= ORDER_LEAST) & (sums["xx"] > 0) & (sums["yy"] > 0)]
    if sums.empty:
        return None
    each = sums["xy"] / np.sqrt(sums["xx"] * sums["yy"])
    return round(float(np.average(each, weights=sums["n"])), 4)


def _bp(value: float) -> float | None:
    return round(1e4 * float(value), 1) if np.isfinite(value) else None
