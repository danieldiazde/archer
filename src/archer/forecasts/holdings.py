"""A paper portfolio that follows the stock score. See docs/paper-portfolio.md.

Only the decisions are stored. The price source restates old prices after splits and
dividends, so the whole value path is computed again from the start on every run.
Nothing here places an order.
"""

import json
import os
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import fsum, inf, isfinite
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.daily import completed_sessions, download
from ..events.earnings import MARKET, usable
from ..events.prices import broken
from ..journal import load_object
from ..sessions import advance, market_hours
from .log import ForecastLog
from .stocks import ARM, BEST, HORIZON, MOST_MISSING, PATIENCE, VERSION

# Limits fixed by the owner on December 24, 2026. No borrowing and no short sales.
MOST_NAMES = 40
WEIGHT = 0.025
MOST_IN_SECTOR = 8

# A held stock stays while it is in this best share. A new one must be in BEST.
STAY = 0.2
INDEX_COST_BP = 5.0
DOLLARS = 10_000.0
SMALLEST_ORDER = 1.0
COMPLETE = 0.95
YEAR = 252

Weights = Mapping[str, float]
Notes = Mapping[date, Mapping[str, Sequence]]
# By round and stock: the last known day and the return until then.
Results = dict[str, dict[str, list]]


@dataclass(frozen=True)
class Round:
    as_of: date  # the session whose close was the last one known
    names: tuple[str, ...]
    cost_bp: dict[str, float]  # buying plus selling once, by trading group
    sectors: dict[str, str]


def check(
    names: Sequence[str], targets: Sequence[float], sectors: Mapping[str, str]
) -> None:
    """Raise if the targets break one of the owner's limits."""
    if len(set(names)) != len(names):
        raise ValueError("A stock appears twice.")
    if len(names) > MOST_NAMES:
        raise ValueError(f"More than {MOST_NAMES} stocks.")
    crowded = Counter(sectors[n] for n in names)
    if any(count > MOST_IN_SECTOR for count in crowded.values()):
        raise ValueError(f"More than {MOST_IN_SECTOR} stocks in one industry.")
    if any(not 0 <= t <= WEIGHT + 1e-12 for t in targets):
        raise ValueError("A target is outside the limit per stock.")
    if fsum(targets) > 1 + 1e-12:
        raise ValueError("Targets need borrowed money.")


def _ranked(scores: Mapping[str, float]) -> list[str]:
    if not all(isfinite(s) for s in scores.values()):
        raise ValueError("A score is not a number.")
    return sorted(scores, key=lambda name: (-scores[name], name))


def _top(order: list[str], share: float) -> list[str]:
    return order[: max(1, round(share * len(order)))] if order else []


def _fit(
    names: Sequence[str], sectors: Mapping[str, str], stuck: Collection[str] = ()
) -> list[str]:
    """The names, in order, that have room next to the stocks that cannot be sold."""
    chosen: list[str] = []
    filled = Counter(sectors[n] for n in stuck)
    for name in names:
        room = len(stuck) + len(chosen) < MOST_NAMES
        if room and filled[sectors[name]] < MOST_IN_SECTOR:
            chosen.append(name)
            filled[sectors[name]] += 1
    return chosen


def choose(
    scores: dict[str, float], sectors: dict[str, str], held: Collection[str]
) -> list[str]:
    """Keep good held stocks first, then add the best new ones, within the limits."""
    order = _ranked(scores)
    stay = [n for n in _top(order, STAY) if n in held]
    new = [n for n in _top(order, BEST) if n not in held]
    return _fit(stay + new, sectors)


def solve(
    stock: Sequence[float],
    cash: float,
    weights: Sequence[float],
    rates: Sequence[float],
    frozen: float = 0.0,
) -> tuple[float, list[float]]:
    """Find the value v after costs, and the targets, with v + costs = value before.

    `rates` is the cost of one trade per dollar, for each stock. `frozen` is money in
    stocks that cannot trade today. The targets shrink rather than borrow around it.
    """
    opening = cash + fsum(stock) + frozen
    total = fsum(weights)

    def targets(v: float) -> list[float]:
        scale = min(v, max(v - frozen, 0.0) / total) if total else 0.0
        return [w * scale for w in weights]

    def cost(v: float) -> float:
        moves = zip(rates, targets(v), stock, strict=True)
        return fsum(r * abs(t - s) for r, t, s in moves)

    # Rates are below 1 and weights sum to at most 1, so v + cost(v) only rises.
    lo, hi = frozen, opening
    if cost(hi):
        for _ in range(100):
            mid = lo + (hi - lo) * 0.5
            if mid == lo or mid == hi:
                break
            if mid + cost(mid) > opening:
                hi = mid
            else:
                lo = mid
    return hi, targets(hi)


class _Prices:
    def __init__(self, frame: pd.DataFrame | None, index: pd.DatetimeIndex) -> None:
        if frame is None or frame.empty:
            self.good = np.zeros(len(index), dtype=bool)
            self.odd = self.good
            self.close = self.open = np.full(len(index), np.nan)
            return
        frame = frame.reindex(index)
        self.good = usable(frame)
        self.odd = broken(frame)
        self.close = frame["Adj Close"].to_numpy(dtype=float)
        self.open = (frame["Open"] * frame["Adj Close"] / frame["Close"]).to_numpy(
            dtype=float
        )


class _Position:
    """One purchase at one open, and what is known about it on each later session."""

    def __init__(
        self,
        prices: _Prices,
        at: int,
        money: float,
        note: Sequence | None,
        index: pd.DatetimeIndex,
    ) -> None:
        self.prices, self.money = prices, money
        # A broken price on the day of purchase is simply what was paid.
        later = np.flatnonzero(prices.odd[at + 1 :])
        # Without one, even a note from after the last session still counts.
        self.cut = at + 1 + int(later[0]) if len(later) else len(index) + 1
        self.priced = bool(prices.good[at])
        self.entry = float(prices.open[at]) if self.priced else np.nan
        days = np.flatnonzero(prices.good[at : self.cut]) + at
        self.days = days if self.priced else days[:0]
        self.last = int(self.days[-1]) if len(self.days) else at - 1
        self.note_at, self.noted = None, 0.0
        if note:
            found = int(index.searchsorted(pd.Timestamp(note[0])))
            if max(at, self.last + 1) <= found < self.cut:
                value = float(note[1])
                if not (isfinite(value) and value >= -1):
                    raise ValueError("A note is not a possible return.")
                self.note_at, self.noted = found, value

    def value(self, s: int) -> float:
        if self.note_at is not None and s >= self.note_at:
            return self.money * (1 + self.noted)
        seen = self.days[self.days <= s]
        if not len(seen):
            return self.money
        return self.money * float(self.prices.close[seen[-1]]) / self.entry

    def gone(self, s: int) -> bool:
        """Whether nothing more is known, so the money counts as cash."""
        end = self.last if self.note_at is None else self.note_at
        # A short silence at the very end may be a late feed.
        late = len(self.prices.good) - 1 - end <= PATIENCE
        return s > end and (s >= self.cut or not late)

    def trades(self, s: int) -> bool:
        return self.priced and s < self.cut and bool(self.prices.good[s])

    def waits(self, s: int) -> bool:
        """Whether more is still to come: a later price, or a later note."""
        if self.note_at is not None and self.note_at > s:
            return True
        return self.priced and bool(self.prices.good[s + 1 : self.cut].any())


def _rate(cost_bp: float) -> float:
    if not (isfinite(cost_bp) and 0 <= cost_bp < 10_000):
        raise ValueError("Invalid cost.")
    return cost_bp / 2 / 1e4


def path(
    rounds: Sequence[Round],
    frames: Mapping[str, pd.DataFrame],
    notes: Notes,
    sessions: Sequence[date],
) -> pd.DataFrame:
    """One row per session from the first purchase on. The value starts at 1.0.

    `notes` says by round and stock how a purchase did until its last known day, and
    never past its sale. It is needed only where prices are missing. `cost` is the
    share of the value paid for trading that day, and `replaced` the share put into
    stocks that were not held. `attrs` holds the last weights, and by round the listed
    stocks that were not bought.
    """
    if any(a.as_of >= b.as_of for a, b in zip(rounds, rounds[1:], strict=False)):
        raise ValueError("Rounds are out of order.")
    if rounds and sessions and sessions[0] > advance(rounds[0].as_of, 1):
        raise ValueError("Prices begin after the first purchase.")
    index = pd.DatetimeIndex(sessions)
    place = {day: i for i, day in enumerate(sessions)}
    trades = {}
    for r in rounds:
        day = advance(r.as_of, 1)
        if day in place:
            trades[place[day]] = r
        elif sessions and sessions[0] <= day <= sessions[-1]:
            raise ValueError(f"No session {day} for a round.")
    columns = ["value", "index", "cash", "stocks", "cost", "replaced"]
    if not trades:
        return pd.DataFrame(columns=columns, index=index[:0])
    start = min(trades)
    market = _Prices(frames.get(MARKET), index)
    if not market.good[start:].all():
        raise ValueError("Incomplete market prices.")
    entry = market.open[start] / (1 - INDEX_COST_BP / 1e4)

    read: dict[str, _Prices] = {}
    held: dict[str, _Position] = {}
    rates: dict[str, float] = {}
    sectors: dict[str, str] = {}
    cash, lines, missed = 1.0, [], {}
    for s in range(start, len(index)):
        paid, replaced = 0.0, np.nan
        if s in trades:
            r = trades[s]
            check(r.names, [WEIGHT] * len(r.names), r.sectors)
            rates |= {n: _rate(bp) for n, bp in r.cost_bp.items()}
            sectors |= r.sectors
            noted = notes.get(r.as_of, {})
            buy = {}
            for name in r.names:
                if name not in read:
                    read[name] = _Prices(frames.get(name), index)
                new = _Position(read[name], s, 0.0, noted.get(name), index)
                # A note proves a price at this open that the source has since lost.
                if new.priced or new.note_at is not None:
                    buy[name] = new
            sell, stuck, ended = {}, {}, 0.0
            for name, position in held.items():
                if position.trades(s):
                    sell[name] = position.money * position.prices.open[s]
                    sell[name] /= position.entry
                elif position.note_at == s:
                    # The price is gone, but the note says what the sale brought.
                    sell[name] = position.value(s)
                elif s < position.cut and position.waits(s):
                    stuck[name] = position
                else:
                    money = position.value(s - 1)
                    cash += money
                    # A stock that left still owes its selling cost.
                    ended += rates[name] * money
            # A stock that cannot be sold keeps its place, so a new one has to wait.
            chosen = _fit([n for n in buy if n not in stuck], sectors, stuck)
            missed[str(r.as_of)] = [n for n in r.names if n not in {*stuck, *chosen}]
            cash -= ended
            names = sorted(sell.keys() | set(chosen))
            stock = [sell.get(n, 0.0) for n in names]
            frozen = fsum(p.value(s - 1) for p in stuck.values())
            before = cash + fsum(stock) + frozen
            value, targets = solve(
                stock,
                cash,
                [WEIGHT if n in chosen else 0.0 for n in names],
                [rates[n] for n in names],
                frozen,
            )
            bought = {n: t for n, t in zip(names, targets, strict=True) if n in chosen}
            shares = [0.0] * len(stuck) + [t / value for t in bought.values()]
            check([*stuck, *bought], shares, sectors)
            paid = before - value + ended
            cash = value - frozen - fsum(targets)
            if cash < -1e-9 * value:
                raise ArithmeticError("The trades need borrowed money.")
            cash = max(cash, 0.0)
            if s != start:
                replaced = fsum(t for n, t in bought.items() if n not in sell) / value
            paid /= before + ended
            for name, target in bought.items():
                buy[name].money = target
            held = stuck | {n: buy[n] for n in bought}
        worth = {n: p.value(s) for n, p in held.items()}
        alive = {n: w for n, w in worth.items() if not held[n].gone(s)}
        total = cash + fsum(worth.values())
        idle = cash + fsum(w for n, w in worth.items() if n not in alive)
        spy = float(market.close[s] / entry)
        lines.append((total, spy, idle / total, len(alive), paid, replaced))
    found = pd.DataFrame(lines, columns=columns, index=index[start:])
    found.attrs = {
        "weights": {n: w / total for n, w in sorted(alive.items())},
        # Of every round, because an unknown loss can hide behind such a stock.
        "not_bought": {day: names for day, names in missed.items() if names},
    }
    return found


def orders(
    before: Weights,
    after: list[str],
    value: float,
    why: Mapping[str, str],
) -> list[dict]:
    """What to trade to reach the targets, in dollars before costs, sells first.

    `before` holds each stock's share of the value. `why` says why a stock leaves.
    """
    found = []
    for ticker in sorted(set(before) | set(after)):
        old, new = before.get(ticker, 0.0), WEIGHT if ticker in after else 0.0
        dollars = (new - old) * value
        if abs(dollars) < SMALLEST_ORDER:
            continue
        if ticker not in after:
            reason = why[ticker]
        else:
            reason = "back to 2.5%" if old else "new"
        side = "buy" if dollars > 0 else "sell"
        found.append(
            {
                "ticker": ticker,
                "side": side,
                "dollars": round(abs(dollars), 2),
                "reason": reason,
            }
        )
    return sorted(found, key=lambda o: (o["side"] != "sell", o["ticker"]))


def _fall(values: pd.Series) -> float:
    series = np.concatenate([[1.0], values.to_numpy(dtype=float)])
    return float((series / np.maximum.accumulate(series) - 1).min())


def summary(path: pd.DataFrame, rounds: Sequence[Round]) -> dict:
    """Results so far. Yearly rates appear only after a year of sessions."""
    if path.empty:
        return {"rounds": 0, "sessions": 0}
    end = path.index[-1].date()
    done = [r for r in rounds if advance(r.as_of, 1) <= end]
    sectors = {n: s for r in done for n, s in r.sectors.items()}
    weights = path.attrs["weights"]
    industries: Counter = Counter()
    for name, weight in weights.items():
        industries[sectors[name]] += weight
    last = path.iloc[-1]
    replaced = path["replaced"].dropna()
    report = {
        "rounds": len(done),
        "sessions": len(path),
        "return": float(last["value"] - 1),
        "index_return": float(last["index"] - 1),
        "difference": float(last["value"] - last["index"]),
        "largest_fall": _fall(path["value"]),
        "index_largest_fall": _fall(path["index"]),
        "costs_paid": float(path["cost"].sum()),
        "replaced_per_round": float(replaced.mean()) if len(replaced) else None,
        "largest_position": max(weights.values(), default=0.0),
        "largest_industry": max(industries.values(), default=0.0),
        "cash": float(last["cash"]),
    }
    if len(path) >= YEAR:
        for key, column in (("yearly", "value"), ("index_yearly", "index")):
            report[key] = float(last[column] ** (YEAR / len(path)) - 1)
    return report


def load(root: Path) -> list[Round]:
    """All locked rounds, oldest first. Refuse one written after its open."""
    found = []
    for file in sorted((root / "book").glob("????-??-??.json")):
        record = load_object(file.read_text())
        as_of = date.fromisoformat(record["as_of"])
        if file.stem != str(as_of):
            raise ValueError(f"{file.name} holds another date.")
        opens = market_hours(advance(as_of, 1))[0]
        if datetime.fromisoformat(record["written_at"]) >= opens:
            raise ValueError(f"{file.name} was written after the open.")
        names = tuple(record["names"])
        check(names, [WEIGHT] * len(names), record["sectors"])
        found.append(Round(as_of, names, record["cost_bp"], record["sectors"]))
    return found


def _shares(
    root: Path, session: date, previous: Round | None
) -> tuple[Weights, str | None]:
    """What is held before the new round, and where that knowledge comes from."""
    if previous is None:
        return {}, None
    file = root / "book" / "summary.json"
    if file.is_file():
        record = load_object(file.read_text())
        # Weights from an older close would be stale.
        if record["last_session"] == str(session):
            return record["weights"], f"weights at the close of {session}"
    return dict.fromkeys(previous.names, WEIGHT), "targets of the last round"


def lock(
    root: Path,
    *,
    session: date,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Choose the stocks from the locked scores and write them down before the open.

    A round that exists is returned as it is and never replaced.
    """
    target = root / "book" / f"{session}.json"
    if target.is_file():
        return load_object(target.read_text())
    database = root / "forecasts.sqlite"
    if not database.is_file():
        raise ValueError("No forecast log.")
    asked = {
        f.body.question.asset: f.body
        for f in ForecastLog(database, clock=clock).read()[0]
        if f.body.arm == ARM
        and f.body.version == VERSION
        and f.body.question.as_of == session
    }
    scores = {n: f.value for n, f in asked.items() if f.value is not None}
    if not scores:
        raise ValueError(f"No scores for {session}.")
    sectors = {
        n: next(
            e.removeprefix("sector:") for e in f.evidence if e.startswith("sector:")
        )
        for n, f in asked.items()
    }
    costs = {n: f.features["cost_bp"] for n, f in asked.items()}
    earlier = [r for r in load(root) if r.as_of < session]
    previous = earlier[-1] if earlier else None
    held = set(previous.names) if previous else set()
    names = choose(scores, sectors, held)
    check(names, [WEIGHT] * len(names), sectors)
    before, source = _shares(root, session, previous)
    # Stocks to be sold still need their cost and industry, even without a score.
    if previous:
        costs = previous.cost_bp | costs
        sectors = previous.sectors | sectors
    stay = set(_top(_ranked(scores), STAY))
    full = Counter(sectors[n] for n in names)
    why = {}
    for name in set(before) - set(names):
        if name not in scores:
            why[name] = "no score"
        elif name in stay and full[sectors[name]] >= MOST_IN_SECTOR:
            why[name] = "industry full"
        else:
            why[name] = "left the best fifth"
    kept = sorted(held | set(names))
    record = {
        "as_of": str(session),
        "names": names,
        "cost_bp": {n: costs[n] for n in kept},
        "sectors": {n: sectors[n] for n in kept},
        "orders": orders(before, names, DOLLARS, why),
        "orders_from": source,
    }
    now = clock()
    if now >= market_hours(advance(session, 1))[0]:
        raise ValueError("A round must be written before the next open.")
    record["written_at"] = now.astimezone(UTC).isoformat()
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = target.with_suffix(".tmp")
    draft.write_text(json.dumps(record, indent=2) + "\n")
    try:
        # Unlike a rename, a link never replaces a file that is already there.
        os.link(draft, target)
    finally:
        draft.unlink()
    return record


def _complete(
    rounds: Sequence[Round],
    prices: Mapping[str, _Prices],
    sessions: Sequence[date],
) -> int | None:
    """The newest session with a market price and prices for nearly all held stocks."""
    for s in range(len(sessions) - 1, -1, -1):
        current = [r for r in rounds if advance(r.as_of, 1) <= sessions[s]]
        if not current:
            return None
        if not prices[MARKET].good[s]:
            continue
        bought = sessions.index(advance(current[-1].as_of, 1))
        seen = []
        for name in current[-1].names:
            days = np.flatnonzero(prices[name].good)
            last = days[-1] if len(days) else -inf
            # Silent for long, or broken: gone. A short silence may be a late feed.
            if s - last > PATIENCE or prices[name].odd[bought + 1 : s + 1].any():
                continue
            seen.append(prices[name].good[s])
        if seen and np.mean(seen) >= COMPLETE:
            return s
    return None


def _read(file: Path) -> dict:
    return load_object(file.read_text()) if file.is_file() else {}


def _silent(
    results: Results, frames: Collection[str], sessions: Sequence[date]
) -> set[str]:
    """Stocks that had a price at the last good update and have none at all now."""
    last: dict[str, str] = {}
    for kept in results.values():
        for name, (day, _) in kept.items():
            last[name] = max(day, last.get(name, day))
    if not last:
        return set()
    newest = sessions.index(date.fromisoformat(max(last.values())))
    # After four weeks without a good update, they may really be gone.
    since = max(newest - PATIENCE, len(sessions) - 1 - HORIZON, 0)
    recent = str(sessions[since])
    return {n for n, day in last.items() if day >= recent and n not in frames}


def _remember(
    results: Results,
    rounds: Sequence[Round],
    prices: Mapping[str, _Prices],
    sessions: Sequence[date],
) -> None:
    """Store what each purchase returned until its sale, or until its last price."""
    index = pd.DatetimeIndex(sessions)
    place = {day: i for i, day in enumerate(sessions)}
    days = [(r, advance(r.as_of, 1)) for r in rounds]
    started = [(r, place[day]) for r, day in days if day in place]
    for r, at in started:
        kept = results.setdefault(str(r.as_of), {})
        for name in r.names:
            p = _Position(prices[name], at, 1.0, None, index)
            if not p.priced:
                continue
            # A stock that cannot trade on a round day is sold at a later one.
            sold = next((s for _, s in started if s > at and p.trades(s)), None)
            if sold is not None:
                result = float(p.prices.open[sold]) / p.entry - 1
                kept[name] = [str(sessions[sold]), result]
            elif name not in kept or kept[name][0] <= str(sessions[p.last]):
                # Older prices never replace a newer result.
                kept[name] = [str(sessions[p.last]), p.value(p.last) - 1]


def _notes(
    root: Path, rounds: Sequence[Round], results: Results
) -> dict[date, dict[str, list]]:
    """What is known of each purchase: its stored result, or a newer weekly note."""
    found = {}
    ends = [*(str(advance(r.as_of, 1)) for r in rounds[1:]), str(date.max)]
    for r, end in zip(rounds, ends, strict=True):
        weekly = _read(root / "notes" / f"{r.as_of}.json")
        known = dict(results.get(str(r.as_of), {}))
        for name in weekly.keys() & set(r.names):
            day, value = weekly[name]
            # The score follows a stock for 20 sessions. A round can be shorter.
            day = min(day, end)
            if name not in known or day > known[name][0]:
                known[name] = [day, value]
        found[r.as_of] = known
    return found


def _hole(
    rounds: Sequence[Round],
    prices: Mapping[str, _Prices],
    notes: Notes,
    sessions: Sequence[date],
) -> str | None:
    """Name a day of purchase without prices for many stocks. The feed lost it."""
    for r in rounds:
        day = advance(r.as_of, 1)
        if day > sessions[-1]:
            break
        at = sessions.index(day)
        blank = [
            n
            for n in r.names
            if not prices[n].good[at]
            # A note only stands in for a stock whose later prices are gone too.
            and (n not in notes[r.as_of] or prices[n].good[at:].any())
        ]
        if len(blank) > MOST_MISSING * len(r.names):
            return f"{len(blank)} stocks have no price on {day}, the day of purchase."
    return None


def _write(file: Path, text: str) -> None:
    draft = file.with_suffix(".tmp")
    draft.write_text(text)
    draft.replace(file)


def update(
    root: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> dict:
    """Compute the value path again and save it. Write nothing on bad data."""
    now = clock()
    rounds = load(root)
    if not rounds or now < market_hours(advance(rounds[0].as_of, 1))[1]:
        return {"status": "not started", "problems": []}
    sessions = completed_sessions(rounds[0].as_of, now)
    names = sorted({n for r in rounds for n in r.names})
    frames = download([MARKET, *names], sessions)
    frames = {t: f for t, f in frames.items() if not f["Close"].isna().all()}
    stored = root / "book" / "results.json"
    results = _read(stored)

    def failed(problem: str) -> dict:
        return {"status": "failed", "problems": [problem]}

    if MARKET not in frames:
        return failed("No market prices.")
    held = [r for r in rounds if advance(r.as_of, 1) <= sessions[-1]][-1].names
    silent = _silent(results, frames, sessions)
    # Two of 40 can leave the market in one week. More looks like a failed download.
    if len(silent) > MOST_MISSING * len(held):
        return failed(f"{len(silent)} stocks lost all prices since the last update.")
    index = pd.DatetimeIndex(sessions)
    prices = {n: _Prices(frames.get(n), index) for n in [MARKET, *names]}
    _remember(results, rounds, prices, sessions)
    notes = _notes(root, rounds, results)
    noted = {n for known in notes.values() for n in known}
    lost = [n for n in names if n not in frames and n not in noted]
    if len(lost) > MOST_MISSING * len(names):
        return failed(f"{len(lost)} stocks have no prices and no note.")
    end = _complete(rounds, prices, sessions)
    if end is None:
        return failed("No session since the first purchase has complete prices.")
    first = sessions.index(advance(rounds[0].as_of, 1))
    if not prices[MARKET].good[first : end + 1].all():
        return failed("Incomplete market prices.")
    if hole := _hole(rounds, prices, notes, sessions[: end + 1]):
        return failed(hole)
    found = path(rounds, frames, notes, sessions[: end + 1])
    report = summary(found, rounds) | {
        "last_session": str(sessions[end]),
        "weights": found.attrs["weights"],
        "not_bought": found.attrs["not_bought"],
        "without_prices": lost,
    }
    table = found[["value", "index", "cash", "stocks"]].round(6)
    table.index = pd.Index(found.index.date, name="session")
    _write(stored, json.dumps(results, indent=1) + "\n")
    _write(root / "book" / "value.csv", table.to_csv())
    _write(root / "book" / "summary.json", json.dumps(report, indent=2) + "\n")
    return report | {"status": "ok", "problems": []}
