"""Exchange dates for daily XNYS paper experiments."""

from datetime import date, datetime
from functools import lru_cache

import pandas_market_calendars as calendars  # type: ignore[import-untyped]


@lru_cache(maxsize=16)
def _year(year: int) -> tuple[date, ...]:
    exchange = calendars.get_calendar("XNYS")
    days = exchange.valid_days(date(year, 1, 1), date(year, 12, 31))
    return tuple(day.date() for day in days)


def advance(origin: date, steps: int) -> date:
    if steps < 0:
        raise ValueError("Session offset must be nonnegative.")
    year = origin.year
    days = _year(year)
    if origin not in days:
        raise ValueError(f"{origin} is not an XNYS session.")
    i = days.index(origin) + steps
    while i >= len(days):
        i -= len(days)
        year += 1
        days = _year(year)
    return days[i]


@lru_cache(maxsize=512)
def window(session: date, n: int) -> tuple[date, ...]:
    # Walk the same exchange calendar as the ledger, including early closures.
    advance(session, 0)
    if n < 1:
        raise ValueError("Positive window required.")
    year = session.year
    days = tuple(d for d in _year(year) if d <= session)
    while len(days) < n:
        year -= 1
        days = _year(year) + days
    return days[-n:]


@lru_cache(maxsize=16)
def _hours(year: int) -> dict[date, tuple[datetime, datetime]]:
    hours = calendars.get_calendar("XNYS").schedule(
        date(year, 1, 1), date(year, 12, 31)
    )
    return {
        s.date(): (op.to_pydatetime(), cl.to_pydatetime())
        for s, op, cl in zip(
            hours.index, hours.market_open, hours.market_close, strict=True
        )
    }


def market_hours(session: date) -> tuple[datetime, datetime]:
    try:
        return _hours(session.year)[session]
    except KeyError as exc:
        raise ValueError(f"{session} is not an XNYS session.") from exc
