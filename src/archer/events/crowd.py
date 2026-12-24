"""Do stocks that jump on heavy trading without company news fall back afterwards?

The plan was fixed in docs/studies/crowd-jumps.md before any result existed.
"""

import hashlib
from bisect import bisect_left
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from ..sessions import market_hours
from .earnings import (
    COMPANIES,
    HORIZONS,
    MARKET,
    PAST,
    PRIMARY,
    SMALL_EDGE_BP,
    SPLIT,
    START,
    STEP,
    TIERS,
    frozen_sessions,
    usable,
)
from .edgar import Edgar, available
from .files import gather, read_rows
from .prices import broken
from .study import forward, summarize

# A jump is this many times the stock's usual daily move, on this many times its
# usual volume.
MOVE, VOLUME = 3.0, 3.0
# News counts if it was filed after the close two sessions before the jump.
NEWS = 2
REPEAT = 21
PEERS = 10
CROWD, REPORTED, FALL = "crowd", "jump_with_filing", "fall_without_filing"


def collect(
    edgar: Edgar, root: Path, *, count: int = COMPANIES, earlier: Path | None = None
) -> dict:
    """Save every 8-K. Any of them may explain a jump.

    `earlier` is the company list of the first study. Its companies are left out, and
    every second one of the rest is taken.
    """
    skip = frozenset(row["cik"] for row in read_rows(earlier)) if earlier else None
    if skip is not None and not skip:
        raise ValueError(f"No earlier companies in {earlier}.")
    used = gather(
        edgar,
        root,
        item=None,
        start=START,
        count=count,
        step=STEP if skip is None else STEP - 1,
        skip=skip or frozenset(),
    )
    return {"companies": used, "filings": len(read_rows(root / "filings.jsonl"))}


def panels(
    frames: dict[str, pd.DataFrame], index: pd.DatetimeIndex
) -> dict[str, np.ndarray]:
    """One row per session and one column per stock. Nothing here looks ahead,
    except the returns, which are named by their horizon."""
    market = frames[MARKET].reindex(index)
    if not usable(market).all():
        raise ValueError("Incomplete market prices.")
    base = np.log(market["Adj Close"])
    names = sorted(frames.keys() - {MARKET})
    parts: dict[str, list[np.ndarray]] = {}
    for name in names:
        frame = frames[name].reindex(index)
        # A return across a broken price is unknown, for the event and for its peers.
        good = pd.Series(usable(frame) & ~broken(frame), index=index)
        move = (np.log(frame["Adj Close"].where(good)) - base).diff()
        volume = frame["Volume"].where(good)
        dollars = (frame["Close"] * frame["Volume"]).where(good)
        # The session itself must not define what is usual.
        whole = good.rolling(PAST + 2).sum().eq(PAST + 2)
        column = {
            "move": move / move.rolling(PAST).std().shift(1),
            "volume": volume / volume.rolling(PAST).median().shift(1),
            "dollars": dollars.rolling(PAST).median().shift(1).where(whole),
        }
        for h in HORIZONS:
            # The next sessions must all trade, or the return is unknown.
            later = good.rolling(h).sum().eq(h).shift(-h, fill_value=False)
            gain = np.expm1(forward(frame, h)) - np.expm1(forward(market, h))
            column[f"return_{h}"] = gain.where(later)
        for key, values in column.items():
            parts.setdefault(key, []).append(values.to_numpy(dtype=float))
    return {key: np.column_stack(values) for key, values in parts.items()} | {
        "names": np.array(names)
    }


def groups(dollars: np.ndarray) -> np.ndarray:
    """Number of the trading group, or -1 for stocks that are left out."""
    result = np.full(dollars.shape, -1)
    for number, (_, floor, _) in reversed(list(enumerate(TIERS))):
        result[dollars >= floor] = number
    return result


def events(
    data: dict[str, np.ndarray], rows: list[dict], index: pd.DatetimeIndex
) -> pd.DataFrame:
    """Every large move on heavy volume, by what was known at that close."""
    closes = [market_hours(day.date())[1] for day in index]
    filed: dict[str, list] = {}
    for row in rows:
        filed.setdefault(row["ticker"], []).append(available(row["accepted"]))
    filed = {ticker: sorted(times) for ticker, times in filed.items()}
    tier = groups(data["dollars"])
    big = (np.abs(data["move"]) >= MOVE) & (data["volume"] >= VOLUME) & (tier >= 0)
    found = []
    for column, name in enumerate(data["names"]):
        times = filed.get(name, [])
        last = -REPEAT - 1
        for at in np.flatnonzero(big[:, column]):
            if at - last <= REPEAT or at < NEWS:
                continue
            last = at
            first = bisect_left(times, closes[at - NEWS])
            news = first < len(times) and times[first] <= closes[at]
            up = data["move"][at, column] > 0
            kind = REPORTED if up and news else CROWD if up else FALL
            if not up and news:
                continue
            found.append((name, column, at, index[at], tier[at, column], kind))
    columns = ["ticker", "column", "at", "session", "tier", "kind"]
    return pd.DataFrame(found, columns=columns)


def edges(
    data: dict[str, np.ndarray],
    table: pd.DataFrame,
    horizon: int,
    dropped: Counter,
    among: np.ndarray | None = None,
) -> pd.Series:
    """Return of each event over the other stocks of its group, from the same open.

    `among` marks the stocks to compare with. By default that is all of them.
    """
    returns, tier = data[f"return_{horizon}"], groups(data["dollars"])
    values, days = [], []
    for column, at, session, number in table[
        ["column", "at", "session", "tier"]
    ].itertuples(index=False):
        own = returns[at, column]
        if not np.isfinite(own):
            dropped[f"no complete {horizon}-session return"] += 1
            continue
        same = tier[at] == number
        if among is not None:
            same &= among
        same[column] = False
        peers = returns[at, same]
        peers = peers[np.isfinite(peers)]
        if len(peers) < PEERS:
            dropped["too few other stocks"] += 1
            continue
        values.append(own - peers.mean())
        days.append(session)
    return pd.Series(values, index=pd.DatetimeIndex(days), dtype=float).sort_index()


def verdict(
    whole: dict, early: dict, late: dict, *, small: float = SMALL_EDGE_BP
) -> str:
    """Pass if such stocks clearly do worse, so that avoiding them helps."""
    parts = (whole, early, late)
    if any("mean_bp" not in p for p in parts):
        return "inconclusive"
    if whole["high_bp"] < 0 and all(p["mean_bp"] < 0 for p in parts):
        return "pass"
    return "fail" if whole["low_bp"] > -small else "inconclusive"


def measure(root: Path) -> dict:
    index = pd.DatetimeIndex(frozen_sessions(root))
    digest = hashlib.sha256((root / "filings.jsonl").read_bytes())
    frames = {}
    for path in sorted((root / "prices").glob("*.csv")):
        digest.update(path.name.encode() + path.read_bytes())
        frames[path.stem] = pd.read_csv(path, index_col=0, parse_dates=True)
    data = panels(frames, index)
    table = events(data, read_rows(root / "filings.jsonl"), index)
    dropped: Counter = Counter()
    split = pd.Timestamp(SPLIT)
    crowd = table[table["kind"] == CROWD]
    report: dict = {
        "through": str(index[-1].date()),
        "inputs": digest.hexdigest(),
        "stocks": len(data["names"]),
        "events": table["kind"].value_counts().to_dict(),
        "horizons": {},
    }
    for h in HORIZONS:
        edge = edges(data, crowd, h, dropped)
        report["horizons"][str(h)] = {
            "all": summarize(edge, "Q"),
            "before_2021": summarize(edge[edge.index < split], "Q"),
            "from_2021": summarize(edge[edge.index >= split], "Q"),
        }
    report["dropped"] = dict(dropped)
    ignored: Counter = Counter()
    report["by_group"] = {
        name: summarize(
            edges(data, crowd[crowd["tier"] == number], PRIMARY, ignored), "Q"
        )
        for number, (name, _, _) in enumerate(TIERS)
    }
    report["compare"] = {
        kind: summarize(
            edges(data, table[table["kind"] == kind], PRIMARY, ignored), "Q"
        )
        for kind in (REPORTED, FALL)
    }
    main = report["horizons"][str(PRIMARY)]
    report["verdict"] = verdict(main["all"], main["before_2021"], main["from_2021"])
    return report
