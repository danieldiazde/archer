"""Write down small buyback offers every night and follow each one on paper.

The rules for the paper trade are those of docs/studies/small-offers.md. Nothing here
places an order.
"""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

from ..data.daily import completed_sessions, download, fill_last_close
from ..events.earnings import usable
from ..events.edgar import NEW_YORK, Edgar
from ..events.files import append_row, read_rows
from ..events.offers import (
    AMENDMENT,
    HANDLING_FEE_USD,
    MIN_SESSIONS,
    OFFER,
    SHARES,
    End,
    Terms,
    amendments_of,
    follow,
    index,
    listed,
    nth_after,
    one_each,
    profit,
    quarters,
    repriced,
    read_amendment,
    read_offer,
    splits,
    worth,
)
from ..sessions import advance, market_hours

FILE = "offers.jsonl"
FIRST_LOOK = timedelta(days=45)
# Filings can enter the index late, and a failed night must be repeated.
AGAIN = timedelta(days=10)
# A halted stock can lack an opening price for a few days.
WAIT_SESSIONS = 5
SHOWN = timedelta(days=60)


class Book:
    """The rows written so far, and the only way to add one."""

    def __init__(self, root: Path, clock: Callable[[], datetime]) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.path, self.clock = root / FILE, clock
        self.rows = read_rows(self.path)

    def add(self, kind: str, **values: object) -> None:
        row = {"kind": kind, "at": self.clock().isoformat()} | values
        append_row(self.path, row)
        self.rows.append(row)

    def of(self, kind: str) -> list[dict]:
        return [r for r in self.rows if r["kind"] == kind]

    def one(self, kind: str) -> dict[str, dict]:
        return {r["offer"]: r for r in self.of(kind)}

    def seen(self) -> dict[str, dict]:
        return {r["accession"]: r for r in self.of("seen")}

    def active(self) -> dict[str, dict]:
        """Offers with complete terms whose paper trade is not over."""
        over = set(self.one("skip")) | set(self.one("closed"))
        return {
            name: row
            for name, row in self.seen().items()
            if row["left_out"] is None and name not in over
        }

    def changes(self, offer: str) -> list[dict]:
        return [r["found"] for r in self.of("amendment") if r["offer"] == offer]


def _terms(row: dict) -> Terms:
    return Terms.model_validate_json(json.dumps(row["terms"]))


def _end(book: Book, row: dict, before: date | None = None) -> End:
    found = _terms(row)
    assert found.expires and found.high is not None
    rows = book.changes(row["accession"])
    if before:
        rows = [r for r in rows if r["filed"] < str(before)]
    return follow(found.expires, found.high, rows)


def _scan(book: Book, edgar: Edgar, today: date) -> tuple[list[str], set[str]]:
    """Record new offers and amendments. Return problems and the offers they hit."""
    scans = book.of("scan")
    since = (
        date.fromisoformat(scans[-1]["through"]) - AGAIN
        if scans
        else today - FIRST_LOOK
    )
    tickers = listed(edgar)
    wanted = quarters(since, today)
    try:
        rows = index(edgar, wanted)
    except requests.HTTPError as exc:
        # The SEC opens the index of a quarter only after its first business day.
        code = None if exc.response is None else exc.response.status_code
        if len(wanted) < 2 or code not in (403, 404):
            raise
        rows = index(edgar, wanted[:-1])
    found = [r for r in rows if str(since) <= r["filed"] <= str(today)]
    offers = one_each((r for r in found if r["form"] == OFFER), tickers)
    changes = one_each((r for r in found if r["form"] == AMENDMENT), tickers)
    problems, blocked = [], set()
    for row in offers:
        if row["accession"] in book.seen():
            continue
        try:
            book.add("seen", **read_offer(edgar, row))
        except requests.RequestException as exc:
            problems.append(f"{row['accession']}: {type(exc).__name__}")
    every = {r["accession"]: r for r in (*offers, *book.seen().values())}
    read = {(r["offer"], r["found"]["accession"]) for r in book.of("amendment")}
    for name, row in book.active().items():
        for change in amendments_of(row, list(every.values()), changes):
            if (name, change["accession"]) in read:
                continue
            try:
                answer = read_amendment(edgar, change | {"ticker": row["ticker"]})
            except requests.RequestException as exc:
                problems.append(f"{change['accession']}: {type(exc).__name__}")
                blocked.add(name)
                continue
            book.add("amendment", offer=name, found=answer)
    if not problems and (not scans or scans[-1]["through"] < str(today)):
        book.add("scan", through=str(today))
    return problems, blocked


def _prices(book: Book, now: datetime) -> tuple[dict[str, pd.DataFrame], date]:
    active = book.active().values()
    first = min((date.fromisoformat(r["filed"]) for r in active), default=None)
    start = min(first or now.date(), now.date()) - timedelta(days=10)
    sessions = completed_sessions(start, now)
    names = sorted({r["ticker"] for r in active})
    frames = download(names, sessions) if names else {}
    fill_last_close(frames, sessions)
    return frames, sessions[-1]


def _shown(frame: pd.DataFrame | None, day: date) -> pd.Series | None:
    """The prices of one session, if they are complete."""
    if frame is None or pd.Timestamp(day) not in frame.index:
        return None
    if not usable(frame.loc[[pd.Timestamp(day)]])[0]:
        return None
    return frame.loc[pd.Timestamp(day)]


def _order(
    book: Book, row: dict, frame: pd.DataFrame | None, session: date
) -> str | None:
    """Decide once whether to buy at the next open, and only before that open.

    Return a problem if the last close is missing, so that the night is tried again.
    """
    buy = advance(session, 1)
    opens = market_hours(buy)[0]
    if book.clock() >= opens:
        return None
    name, found = row["accession"], _terms(row)
    assert found.low is not None
    known = _end(book, row)
    if known.how != "end not found":
        book.add("skip", offer=name, reason="ended before the purchase")
        return None
    if known.expires < nth_after(buy, MIN_SESSIONS):
        book.add("skip", offer=name, reason="expires too soon")
        return None
    assert found.high is not None
    if repriced(found.low, found.high, book.changes(name)):
        book.add("skip", offer=name, reason="price changed, read it yourself")
        return None
    last = _shown(frame, session)
    if frame is None or last is None:
        return f"{row['ticker']}: no price for {session} yet"
    if splits(frame, date.fromisoformat(row["filed"])) != 1:
        book.add("skip", offer=name, reason="stock split after the filing")
    elif not worth(found.low, float(last["Close"])):
        book.add("skip", offer=name, reason="no gap at the last close")
    elif book.clock() < opens:
        book.add("order", offer=name, buy=str(buy), close=float(last["Close"]))
    return None


def _buy(
    book: Book, row: dict, order: dict, frame: pd.DataFrame | None, session: date
) -> None:
    name, buy = row["accession"], date.fromisoformat(order["buy"])
    if session < buy:
        return
    if _end(book, row, before=buy).how != "end not found":
        book.add("skip", offer=name, reason="ended before the purchase")
        return
    day = _shown(frame, buy)
    if frame is None or day is None:
        if session >= nth_after(buy, WAIT_SESSIONS):
            book.add("skip", offer=name, reason="no opening price")
        return
    low = _terms(row).low
    assert low is not None
    if splits(frame, date.fromisoformat(row["filed"]), buy) != 1:
        book.add("skip", offer=name, reason="stock split after the filing")
        return
    opened = float(day["Open"]) * splits(frame, buy)
    if not worth(low, opened):
        book.add("skip", offer=name, reason="too late")
    else:
        book.add("bought", offer=name, session=str(buy), open=opened)


def _close(
    book: Book, row: dict, bought: dict, frame: pd.DataFrame | None, session: date
) -> str | None:
    """Close a trade whose money has arrived. Return a problem if it cannot."""
    end, buy = _end(book, row), date.fromisoformat(bought["session"])
    if end.how != "paid" and end.session > session:
        return None
    if frame is None:
        return f"{row['ticker']}: no prices to close the trade"
    if end.how == "paid":
        assert end.price is not None
        day, price = end.session, end.price
    else:
        later = frame[usable(frame)].loc[pd.Timestamp(end.session) :]
        if later.empty:
            return f"{row['ticker']}: no price to sell at since {end.session}"
        day = later.index[0].date()
        price = float(later["Open"].iloc[0]) * splits(frame, day)
    shares = SHARES * splits(frame, buy, day)
    money = shares * price
    book.add(
        "closed",
        offer=row["accession"],
        how=end.how,
        session=str(day),
        price=price,
        shares=shares,
        money=round(money, 2),
        profit=round(profit(bought["open"], money), 2),
        profit_without_fee=round(profit(bought["open"], money, fee=0), 2),
    )
    return None


def _report(book: Book, session: date, today: date, problems: list[str]) -> dict:
    seen, orders, bought = book.seen(), book.one("order"), book.one("bought")
    new = [
        {
            "ticker": r["ticker"],
            "filed": r["filed"],
            "status": r["left_out"] or "complete terms",
            "url": r["url"],
        }
        for r in seen.values()
        if r["ticker"]
        and datetime.fromisoformat(r["at"]).astimezone(NEW_YORK).date() == today
    ]
    pending = []
    for name, row in book.active().items():
        if name not in orders:
            continue
        low = _terms(row).low
        assert low is not None
        paid = bought[name]["open"] if name in bought else orders[name]["close"]
        expected = profit(paid, SHARES * low)
        pending.append(
            {
                "ticker": row["ticker"],
                "state": "bought" if name in bought else "to buy",
                "buy": orders[name]["buy"],
                "price": round(paid, 4),
                "lowest_offer": low,
                "expires": str(_end(book, row).expires),
                "expected_profit_usd": round(expected, 2),
                "expected_without_fee_usd": round(expected + HANDLING_FEE_USD, 2),
                "url": row["url"],
            }
        )
    closed = [
        {
            "ticker": seen[r["offer"]]["ticker"],
            "how": r["how"],
            "session": r["session"],
            "profit_usd": r["profit"],
            "profit_without_fee_usd": r["profit_without_fee"],
        }
        for r in book.of("closed")
    ]
    reading = [
        {"ticker": r["ticker"], "expires": r["terms"]["expires"], "url": r["url"]}
        for r in seen.values()
        if r["left_out"] == "read it yourself"
        and date.fromisoformat(r["filed"]) >= today - SHOWN
        and (r["terms"]["expires"] is None or r["terms"]["expires"] >= str(today))
    ]
    total = round(sum(r["profit_usd"] for r in closed), 2)
    return {
        "session": str(session),
        "summary": (
            f"{len(new)} new, {len(pending)} open, {len(closed)} closed with "
            f"{'-' if total < 0 else ''}${abs(total):.2f}, {len(reading)} to read, "
            f"{len(problems)} problems"
        ),
        "new": new,
        "open": pending,
        "closed": closed,
        "total_profit_usd": total,
        "total_without_fee_usd": round(
            sum(r["profit_without_fee_usd"] for r in closed), 2
        ),
        "read_yourself": reading,
        "problems": problems,
    }


def run(
    root: Path,
    *,
    edgar: Edgar,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Safe to repeat. Run once a night, after the close."""
    book = Book(root, clock)
    now = clock()
    today = now.astimezone(NEW_YORK).date()
    problems, blocked = _scan(book, edgar, today)
    frames, session = _prices(book, now)
    for name, row in book.active().items():
        frame = frames.get(row["ticker"])
        # An unread amendment could change the decision or the end.
        if name in blocked:
            continue
        if name not in book.one("order"):
            if missing := _order(book, row, frame, session):
                problems.append(missing)
        elif name not in book.one("bought"):
            _buy(book, row, book.one("order")[name], frame, session)
        if name in book.one("bought"):
            stuck = _close(book, row, book.one("bought")[name], frame, session)
            if stuck:
                problems.append(stuck)
    return _report(book, session, today, problems)
