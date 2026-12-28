"""How far SPY could fall, read from the size of the moves expected. Never which way.

The page for readers is docs/gauge.md. The study of three more signs, which also
measures the past falls that the gauge needs, is planned in docs/studies/market-signs.md.
"""

import gzip
import io
from bisect import bisect_left, bisect_right, insort
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ..analytics.dm import diebold_mariano
from ..analytics.losses import qlike_loss
from ..data.daily import FIELDS, completed_sessions, download, validate
from ..features.implied_vol import vix_to_daily_variance
from ..models.dataset import build_har_inputs
from ..models.log_har import FLOOR
from .arms import History

SPY = "SPY"
# The arm of the nightly log whose forecasts the gauge reads.
MODEL = "log_har_vix@1"
VIX, VIX3M, VVIX, SKEW = INDEXES = ("^VIX", "^VIX3M", "^VVIX", "^SKEW")
FIRST, LAST = date(2006, 1, 3), date(2026, 12, 24)
PRICES = "prices.csv.gz"
MAIN = 5
# The size of a fall that counts as large, by number of sessions.
FALLS = {1: 0.02, 5: 0.04, 21: 0.08}
WARMUP = 756
LEAST_DAYS = 2_500
MOST_GAPS = 0.05
LEAST_GAIN = 0.02
# An index that shows one value for longer than this has stopped, not calmed down.
LONGEST_REPEAT = 10
# The gauge needs this many completed falls before it says anything. About a year.
LEAST_FALLS = 252
WORST = 20
# Calm is rougher than less than a third of all evenings, rough than at least four fifths.
CALM, ROUGH = 1 / 3, 4 / 5
NIGHTLY_FROM = pd.Timestamp("2015-01-02")


def save_prices(
    root: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> None:
    """Save the prices once. Later calls leave them alone."""
    path = root / PRICES
    if path.is_file():
        return
    sessions = tuple(d for d in completed_sessions(FIRST, clock()) if d <= LAST)
    if sessions[-1] != LAST:
        raise ValueError("The period of the study is not over.")
    frames = download((SPY, *INDEXES), sessions)
    if gone := [name for name in (SPY, *INDEXES) if name not in frames]:
        raise ValueError(f"No prices for {', '.join(gone)}.")
    # An index can have a row on a holiday, and the provider then adds one to SPY too.
    spy = frames[SPY]
    spy = spy[spy.index.isin(pd.DatetimeIndex(sessions))]
    validate(spy, sessions)
    table = spy[list(FIELDS)].copy()
    for name in INDEXES:
        table[name] = frames[name]["Close"].reindex(table.index)
    text = io.StringIO()
    table.to_csv(text, index_label="Date")
    root.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_bytes(gzip.compress(text.getvalue().encode("utf8"), mtime=0))
    draft.replace(path)


def _load(root: Path) -> tuple[History, pd.DataFrame]:
    """The prices of SPY and the four indexes, with a gap where a value is missing."""
    table = pd.read_csv(root / PRICES, index_col="Date", parse_dates=True)
    levels = table[list(INDEXES)].astype(float)
    levels = levels.where(np.isfinite(levels) & (levels > 0))
    implied = vix_to_daily_variance(levels[VIX].dropna())
    return History.build(table[list(FIELDS)], implied), levels


def _designs(
    history: History, levels: pd.DataFrame
) -> tuple[pd.Index, np.ndarray, np.ndarray, np.ndarray]:
    """The days, what the old and the new model see, and the days both can use."""
    variance = history.variance
    inputs = build_har_inputs(variance=variance, as_of=variance.index[-1])
    inputs["implied"] = history.implied.reindex(inputs.index)
    old = np.log(inputs.clip(lower=FLOOR))
    levels = levels.reindex(inputs.index)
    signs = pd.DataFrame(
        {
            "slope": np.log(levels[VIX] / levels[VIX3M]),
            "vvix": np.log(levels[VVIX]),
            "skew": np.log(levels[SKEW]),
        }
    )
    new = old.join(signs)
    ones = np.ones((len(old), 1))
    return (
        inputs.index,
        np.hstack([ones, old.to_numpy()]),
        np.hstack([ones, new.to_numpy()]),
        np.isfinite(new.to_numpy()).all(axis=1),
    )


def _targets(variance: pd.Series, horizon: int) -> np.ndarray:
    """Mean variance of the next sessions, with a gap where they are not complete."""
    return variance.rolling(horizon).mean().shift(-horizon).to_numpy()


def _walk(
    design: np.ndarray, target: np.ndarray, usable: np.ndarray, horizon: int
) -> np.ndarray:
    """Learn anew every day from outcomes complete by its close, then forecast.

    The same arithmetic as the nightly log's LogHARForecaster, for many days at once.
    """
    target = np.maximum(target, FLOOR)
    forecast = np.full(len(target), np.nan)
    rows = np.flatnonzero(usable)
    # The outcome of row s needs the sessions up to s + horizon.
    known = np.searchsorted(rows, np.arange(len(target)) - horizon, side="right")
    x, y = design[rows], target[rows]
    logs = np.log(y)
    for day in rows:
        n = known[day]
        if n < WARMUP:
            continue
        weights = np.linalg.lstsq(x[:n], logs[:n], rcond=None)[0]
        scale = np.mean(y[:n] / np.exp(x[:n] @ weights))
        forecast[day] = scale * np.exp(design[day] @ weights)
    return forecast


def _longest_repeat(values: pd.Series) -> int:
    values = values.dropna()
    return int(values.groupby((values != values.shift()).cumsum()).size().max())


def _coverage(usable: np.ndarray, levels: pd.DataFrame, days: pd.Index) -> dict:
    """How many days the prices allow, without looking at any result."""
    if gone := [name for name in INDEXES if levels[name].isna().all()]:
        raise ValueError(f"No values for {', '.join(gone)}.")
    seen = levels.reindex(days).notna().to_numpy()
    # From the day on which the youngest index had begun.
    start = int(max(column.argmax() for column in seen.T))
    whole = seen[start:].all(axis=1)
    return {
        "from": f"{days[start]:%Y-%m-%d}",
        "sessions": len(whole),
        "missing": int((~whole).sum()),
        "missing_by_index": {
            name: int(count)
            for name, count in zip(INDEXES, (~seen[start:]).sum(axis=0), strict=True)
        },
        "starts": {x: f"{levels[x].first_valid_index():%Y-%m-%d}" for x in INDEXES},
        "longest_repeat": {x: _longest_repeat(levels[x]) for x in INDEXES},
        "forecasts": max(0, int(usable.sum()) - WARMUP - MAIN),
    }


def coverage(root: Path) -> dict:
    """Whether the saved prices are enough. Raise if the plan says to stop."""
    history, levels = _load(root)
    days, _, _, usable = _designs(history, levels)
    found = _coverage(usable, levels, days)
    if found["missing"] > MOST_GAPS * found["sessions"]:
        raise ValueError(f"Too many days without an index value: {found}")
    if max(found["longest_repeat"].values()) > LONGEST_REPEAT:
        raise ValueError(f"An index repeats one value for too long: {found}")
    if found["forecasts"] < LEAST_DAYS:
        raise ValueError(f"Too few days with a forecast: {found}")
    return found


def _compare(
    target: np.ndarray, old: np.ndarray, new: np.ndarray, days: pd.Index, horizon: int
) -> dict:
    """How much lower the error of the new model is, on days that both answered."""
    both = np.isfinite(target) & np.isfinite(old) & np.isfinite(new)
    if not both.any():
        return {"days": 0, "gain": None}
    index = days[both]
    real = pd.Series(np.maximum(target[both], FLOOR), index=index)
    before = qlike_loss(realized=real, forecast=pd.Series(old[both], index=index))
    after = qlike_loss(realized=real, forecast=pd.Series(new[both], index=index))
    half = len(index) // 2

    def gain(part: slice) -> float:
        return float(1 - after.iloc[part].mean() / before.iloc[part].mean())

    tested = diebold_mariano(loss_a=after, loss_b=before, horizon=horizon)
    return {
        "days": len(index),
        "from": f"{index[0]:%Y-%m-%d}",
        "to": f"{index[-1]:%Y-%m-%d}",
        "gain": gain(slice(None)),
        "p": tested.p_value,
        "first_half": gain(slice(half)),
        "second_half": gain(slice(half, None)),
        "second_half_from": f"{index[half]:%Y-%m-%d}",
    }


def verdict(main: Mapping) -> str:
    if main["gain"] <= 0:
        return "fail"
    halves = main["first_half"] > 0 and main["second_half"] > 0
    if main["gain"] >= LEAST_GAIN and main["p"] < 0.05 and halves:
        return "pass"
    return "inconclusive"


def _deepest(close: pd.Series, horizon: int) -> pd.Series:
    """The lowest close of the next sessions against this one, in logarithms."""
    logs = np.log(close)
    ahead = pd.concat([logs.shift(-k) for k in range(1, horizon + 1)], axis=1)
    return ahead.min(axis=1, skipna=False) - logs


def _limit(horizon: int) -> float:
    return float(np.log1p(-FALLS[horizon]))


def _so_far(forecast: np.ndarray, deepest: np.ndarray, horizon: int) -> pd.DataFrame:
    """Each evening's chance of a large fall, the usual one, and how rough it was.

    Chances come from falls complete by then. Roughness is the share of all earlier
    evenings with a smaller forecast.
    """
    unit = np.sqrt(horizon * forecast)
    scaled = deepest / unit
    limit = _limit(horizon)
    pool: list[float] = []
    evenings: list[float] = []
    large = 0
    rows = np.full((len(forecast), 3), np.nan)
    for day in range(len(forecast)):
        done = day - horizon
        if done >= 0 and np.isfinite(scaled[done]):
            insort(pool, float(scaled[done]))
            large += deepest[done] <= limit
        if len(pool) >= LEAST_FALLS and np.isfinite(unit[day]):
            rows[day] = (
                bisect_right(pool, limit / unit[day]) / len(pool),
                large / len(pool),
                bisect_left(evenings, forecast[day]) / len(evenings),
            )
        if np.isfinite(forecast[day]):
            insort(evenings, float(forecast[day]))
    return pd.DataFrame(rows, columns=["chance", "usual", "rougher_than"])


def _record(said: pd.DataFrame, deepest: np.ndarray, horizon: int) -> dict:
    """Did large falls come as often as the gauge said, and more often when it warned?"""
    known = said.chance.notna().to_numpy() & np.isfinite(deepest)
    if not known.any():
        return {"days": 0}
    part = said[known].assign(came=deepest[known] <= _limit(horizon))
    fifth = pd.qcut(part.chance.rank(method="first"), 5, labels=False)
    error = ((part.chance - part.came) ** 2).mean()
    plain = ((part.usual - part.came) ** 2).mean()
    return {
        "days": len(part),
        "said": float(part.chance.mean()),
        "came": float(part.came.mean()),
        "gain_over_usual": float(1 - error / plain) if plain else None,
        "fifths": [
            {"said": float(x.chance.mean()), "came": float(x.came.mean())}
            for _, x in part.groupby(fifth)
        ],
    }


def word(rougher_than: float) -> str:
    """How the next week looks against the evenings before."""
    if rougher_than < CALM:
        return "calm"
    return "rough" if rougher_than >= ROUGH else "normal"


def _worst(close: pd.Series, days: pd.Index, said: Mapping[int, pd.DataFrame]) -> dict:
    """The worst single days, and what the gauge said the evening before."""
    change = close.pct_change().reindex(days).to_numpy()
    week, day = said[MAIN], said[1]
    ready = (week.chance.notna() & day.chance.notna()).to_numpy()
    after = np.flatnonzero(ready[:-1]) + 1
    worst = after[np.argsort(change[after], kind="stable")][:WORST]
    words = [word(week.rougher_than[k - 1]) for k in after]
    return {
        "from": f"{days[after[0]]:%Y-%m-%d}",
        "days": [
            {
                "day": f"{days[k]:%Y-%m-%d}",
                "change": float(change[k]),
                "word_before": word(week.rougher_than[k - 1]),
                "rougher_than": float(week.rougher_than[k - 1]),
                "chance_before": float(day.chance[k - 1]),
                "usual_before": float(day.usual[k - 1]),
            }
            for k in worst
        ],
        "share_of_evenings": {
            name: words.count(name) / len(words) for name in ("calm", "normal", "rough")
        },
    }


def _nightly(
    design: np.ndarray,
    target: np.ndarray,
    usable: np.ndarray,
    old: np.ndarray,
    horizon: int,
    days: pd.Index,
) -> dict:
    """The nightly log learns from 2015 on. Its usual forecast against this one, on all
    evenings that both have and on the roughest fifth."""
    late = np.asarray(days >= NIGHTLY_FROM)
    short = _walk(design, target, usable & late, horizon)
    both = np.isfinite(short) & np.isfinite(old)
    if not both.any():
        return {"days": 0}
    ratio, level = short[both] / old[both], old[both]
    return {
        "days": int(both.sum()),
        "all": float(np.median(ratio)),
        "rough": float(np.median(ratio[level >= np.quantile(level, ROUGH)])),
    }


def measure(root: Path) -> dict:
    """The registered comparison, the past falls for the gauge, and its record."""
    history, levels = _load(root)
    found = coverage(root)
    days, seen_old, seen_new, usable = _designs(history, levels)
    vix = levels[VIX]
    calm = (vix < vix.expanding().median()).reindex(days).to_numpy()
    compared, said, falls, records, nightly = {}, {}, {}, {}, {}
    for horizon in FALLS:
        target = _targets(history.variance, horizon)
        old = _walk(seen_old, target, usable, horizon)
        new = _walk(seen_new, target, usable, horizon)
        compared[horizon] = _compare(target, old, new, days, horizon)
        deepest = _deepest(history.close, horizon).reindex(days).to_numpy()
        said[horizon] = _so_far(old, deepest, horizon)
        records[str(horizon)] = _record(said[horizon], deepest, horizon)
        nightly[str(horizon)] = _nightly(seen_old, target, usable, old, horizon, days)
        whole = np.isfinite(old) & np.isfinite(deepest)
        scaled = deepest[whole] / np.sqrt(horizon * old[whole])
        falls[str(horizon)] = {
            "fall": FALLS[horizon],
            "usual": float(np.mean(deepest[whole] <= _limit(horizon))),
            "scaled": sorted(round(float(x), 4) for x in scaled),
        }
        if horizon == MAIN:
            quiet = np.where(calm, new, np.nan)
            on_calm = _compare(target, old, quiet, days, horizon)
            evenings = sorted(float(f"{x:.4g}") for x in old[np.isfinite(old)])
    main = compared[MAIN]
    return {
        "verdict": verdict(main),
        "main": main,
        "other_horizons": {str(h): x for h, x in compared.items() if h != MAIN},
        "calm_days": on_calm,
        "prices": found,
        "nightly_against_study": nightly,
        "record": records,
        "worst": _worst(history.close, days, said),
        "gauge": {
            "from": main["from"],
            "to": main["to"],
            "falls": falls,
            "evenings": evenings,
        },
    }


def reading(forecasts: Mapping[int, float], past: Mapping) -> dict:
    """What tonight's forecasts mean, from the past that `measure` saved."""
    rows = []
    for horizon in FALLS:
        falls = past["falls"][str(horizon)]
        scaled: Sequence[float] = falls["scaled"]
        size = horizon * forecasts[horizon]
        if not scaled or not 0 < size < np.inf:
            raise ValueError("The gauge needs past falls and a positive forecast.")
        unit = float(np.sqrt(size))
        rows.append(
            {
                "sessions": horizon,
                "fall": falls["fall"],
                "chance": bisect_right(scaled, np.log1p(-falls["fall"]) / unit)
                / len(scaled),
                "usual": falls["usual"],
                "one_in_twenty": float(-np.expm1(np.quantile(scaled, 0.05) * unit)),
            }
        )
    if not (evenings := past["evenings"]):
        raise ValueError("The gauge needs past evenings.")
    rougher_than = bisect_left(evenings, forecasts[MAIN]) / len(evenings)
    return {"word": word(rougher_than), "rougher_than": rougher_than, "rows": rows}
