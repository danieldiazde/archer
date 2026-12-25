"""Do stocks that jump on earnings keep rising for a month?

The plan was fixed in docs/studies/earnings-drift.md before any result existed.
"""

import hashlib
from collections import Counter
from collections.abc import Callable, Collection
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.daily import completed_sessions, download
from .edgar import Edgar, available, decision_session
from .files import gather, read_rows
from .study import forward, summarize

START = date(2015, 1, 2)
SPLIT = date(2021, 1, 1)
HORIZONS = (5, 21, 63)
PRIMARY = 21
MARKET = "SPY"
# Every third company reaches well below the largest ones.
COMPANIES, STEP = 1000, 3
REPEAT = timedelta(days=30)
SETTLED = 5
PAST = 63
MEMORY, ENOUGH = 252, 100
TOP = 0.8
# Median dollars traded per day, and the assumed cost of buying and selling once.
TIERS = (("large", 50e6, 10.0), ("middle", 10e6, 25.0), ("small", 2e6, 60.0))
SMALL_EDGE_BP = 25.0
PRICES = ["Open", "High", "Low", "Close", "Adj Close"]


def collect(edgar: Edgar, root: Path, *, count: int = COMPANIES) -> dict:
    used = gather(edgar, root, item="2.02", start=START, count=count, step=STEP)
    return {"companies": used, "filings": len(read_rows(root / "filings.jsonl"))}


def save_prices(
    root: Path,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    extra: Collection[str] = (),
    floor: float = 0.0,
    start: date | None = None,
) -> dict:
    """Freeze the prices once, so that the study can be repeated exactly.

    Stocks whose usual trading never reached the floor are listed in thin.txt instead.
    """
    folder = root / "prices"
    folder.mkdir(exist_ok=True)
    through = root / "through.txt"
    if not through.exists():
        # The newest prices can be blank or revised for days.
        days = completed_sessions(start or START, clock())
        through.write_text(str(days[-1 - SETTLED]))
    sessions = frozen_sessions(root, start)
    wanted = {MARKET, *extra}
    wanted |= {r["ticker"] for r in read_rows(root / "filings.jsonl")}
    listed = root / "thin.txt"
    thin = set(listed.read_text().split()) if listed.exists() else set()
    have = {p.stem for p in folder.glob("*.csv")} | thin
    missing = sorted(wanted - have)
    for i in range(0, len(missing), 60):
        for ticker, frame in download(missing[i : i + 60], sessions).items():
            if frame["Close"].isna().all():
                continue
            have.add(ticker)
            if floor and usual(frame) < floor:
                with listed.open("a", encoding="utf8") as out:
                    out.write(f"{ticker}\n")
            else:
                # A run that dies while writing must not leave a half file behind.
                part = folder / f"{ticker}.part"
                frame.to_csv(part)
                part.replace(folder / f"{ticker}.csv")
    return {"saved": len(have & wanted), "missing": sorted(wanted - have)}


def usual(frame: pd.DataFrame) -> float:
    """The highest usual trading per day that the stock ever reached, in dollars."""
    dollars = frame["Close"] * frame["Volume"]
    return float(dollars.rolling(PAST, min_periods=1).median().max())


def frozen_sessions(root: Path, start: date | None = None) -> tuple[date, ...]:
    last = date.fromisoformat((root / "through.txt").read_text())
    noon = datetime(last.year, last.month, last.day, 12, tzinfo=UTC)
    return completed_sessions(start or START, noon + timedelta(days=1))


def usable(frame: pd.DataFrame) -> np.ndarray:
    """Mark sessions with complete, consistent prices and some trading."""
    prices = frame[PRICES]
    ends = frame[["Open", "Close"]]
    good = np.isfinite(prices).all(axis=1) & (prices > 0).all(axis=1)
    good &= frame["Volume"] > 0
    good &= (frame["Low"] <= ends.min(axis=1)) & (frame["High"] >= ends.max(axis=1))
    return good.to_numpy()


def tier(dollars: float) -> str | None:
    return next((name for name, floor, _ in TIERS if dollars >= floor), None)


def events(
    rows: list[dict],
    frames: dict[str, pd.DataFrame],
    sessions: tuple[date, ...],
    dropped: Counter,
) -> pd.DataFrame:
    """One line per announcement, with what was known at the close before entry."""
    index = pd.DatetimeIndex(sessions)
    place = {day: i for i, day in enumerate(sessions)}
    market = frames[MARKET].reindex(index)
    if not usable(market).all():
        raise ValueError("Incomplete market prices.")
    by_ticker: dict[str, list[datetime]] = {}
    for row in rows:
        by_ticker.setdefault(row["ticker"], []).append(available(row["accepted"]))
    found = []
    for ticker, times in sorted(by_ticker.items()):
        if ticker not in frames:
            dropped["no prices"] += len(times)
            continue
        frame = frames[ticker].reindex(index)
        good = usable(frame)
        hedged = np.log(frame["Adj Close"]) - np.log(market["Adj Close"])
        daily = hedged.diff().to_numpy()
        level = hedged.to_numpy()
        dollars = (frame["Close"] * frame["Volume"]).to_numpy()
        later = {
            h: (np.expm1(forward(frame, h)) - np.expm1(forward(market, h))).to_numpy()
            for h in HORIZONS
        }
        previous = None
        for known in sorted(times):
            if previous and known - previous <= REPEAT:
                dropped["repeat"] += 1
                continue
            day = decision_session(known, sessions)
            if day is None:
                dropped["outside the sample"] += 1
                continue
            previous = known
            # The two sessions around the filing cover a release just before it.
            before, after = place[day] - 1, place[day] + 1
            if before < PAST or not good[before - PAST : after + 1].all():
                dropped["incomplete history"] += 1
                continue
            size = tier(float(np.median(dollars[before - PAST + 1 : before + 1])))
            if size is None:
                dropped["too thinly traded"] += 1
                continue
            spread = daily[before - PAST + 1 : before + 1].std() * np.sqrt(2)
            line = {
                "ticker": ticker,
                "at": after,
                "session": index[after],
                "tier": size,
                "surprise": (level[after] - level[before]) / spread,
            }
            for h in HORIZONS:
                whole = good[after + 1 : after + h + 1]
                if len(whole) == h and not whole.all():
                    dropped[f"prices stop within {h} sessions"] += 1
                    line[str(h)] = np.nan
                else:
                    line[str(h)] = later[h][after]
            found.append(line)
    columns = ["ticker", "at", "session", "tier", "surprise", *map(str, HORIZONS)]
    return pd.DataFrame(found, columns=columns)


def choose(table: pd.DataFrame) -> pd.Series:
    """Pick surprises above the top-fifth line of the year before, in the same tier."""
    picks = pd.Series(pd.NA, index=table.index, dtype="boolean")
    for _, group in table.groupby("tier"):
        group = group.sort_values("at")
        at, size = group["at"].to_numpy(), group["surprise"].to_numpy()
        first = np.searchsorted(at, at - MEMORY)
        last = np.searchsorted(at, at)
        for row, value, a, b in zip(group.index, size, first, last, strict=True):
            if b - a >= ENOUGH:
                picks[row] = value >= np.quantile(size[a:b], TOP)
    return picks


def edges(table: pd.DataFrame, picks: pd.Series, horizon: int) -> pd.DataFrame:
    """Return of each pick over every announcer in its tier and quarter."""
    known = table[picks.notna() & table[str(horizon)].notna()]
    quarter = known["session"].dt.to_period("Q")
    peers = known.groupby(["tier", quarter])[str(horizon)].transform("mean")
    chosen = picks[known.index].astype(bool)
    gross = (known[str(horizon)] - peers)[chosen]
    names = known["tier"][chosen]
    cost = names.map({name: bp / 1e4 for name, _, bp in TIERS}).astype(float)
    return pd.DataFrame(
        {
            "tier": names.to_numpy(),
            "gross": gross.to_numpy(),
            "net": (gross - cost).to_numpy(),
        },
        index=pd.DatetimeIndex(known["session"][chosen]),
    ).sort_index()


def verdict(whole: dict, early: dict, late: dict) -> str:
    parts = (whole, early, late)
    if any("mean_bp" not in p for p in parts):
        return "inconclusive"
    if whole["low_bp"] > 0 and all(p["mean_bp"] > 0 for p in parts):
        return "pass"
    return "fail" if whole["high_bp"] < SMALL_EDGE_BP else "inconclusive"


def measure(root: Path) -> dict:
    sessions = frozen_sessions(root)
    digest = hashlib.sha256((root / "filings.jsonl").read_bytes())
    frames = {}
    for path in sorted((root / "prices").glob("*.csv")):
        digest.update(path.name.encode() + path.read_bytes())
        frames[path.stem] = pd.read_csv(path, index_col=0, parse_dates=True)
    dropped: Counter = Counter()
    table = events(read_rows(root / "filings.jsonl"), frames, sessions, dropped)
    picks = choose(table)
    report: dict = {
        "through": str(sessions[-1]),
        "inputs": digest.hexdigest(),
        "announcements": len(table),
        "ranked": int(picks.notna().sum()),
        "dropped": dict(dropped),
        "horizons": {},
    }
    split = pd.Timestamp(SPLIT)
    for h in HORIZONS:
        edge = edges(table, picks, h)
        net = edge["net"]
        report["horizons"][str(h)] = {
            "gross": summarize(edge["gross"], "Q"),
            "net": summarize(net, "Q"),
            "net_before_2021": summarize(net[net.index < split], "Q"),
            "net_from_2021": summarize(net[net.index >= split], "Q"),
            "net_by_tier": {
                name: summarize(net[edge["tier"] == name], "Q") for name, _, _ in TIERS
            },
        }
    main = report["horizons"][str(PRIMARY)]
    report["verdict"] = verdict(
        main["net"], main["net_before_2021"], main["net_from_2021"]
    )
    return report
