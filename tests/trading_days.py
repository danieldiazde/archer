"""Trading days for the tests, taken straight from the exchange's calendar."""

from datetime import date, timedelta

import pandas_market_calendars as calendars


def window(last: date, count: int) -> tuple[date, ...]:
    """The last `count` trading days up to and including this one."""
    start = last - timedelta(days=2 * count + 14)
    days = calendars.get_calendar("XNYS").valid_days(start, last)
    found = tuple(day.date() for day in days)[-count:]
    assert len(found) == count and found[-1] == last
    return found
