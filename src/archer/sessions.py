"""Exchange dates for daily XNYS paper experiments."""

from datetime import date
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
