"""The days and hours on which the New York Stock Exchange trades."""

from datetime import date

import pytest

from archer.sessions import advance, market_hours


def test_steps_over_weekends_holidays_and_new_year():
    assert advance(date(2024, 9, 20), 1) == date(2024, 9, 23)
    assert advance(date(2025, 7, 3), 1) == date(2025, 7, 7)
    assert advance(date(2025, 12, 31), 1) == date(2026, 1, 2)
    # The Friday after Thanksgiving closes at 13:00 in New York, 18:00 UTC.
    assert market_hours(date(2025, 11, 28))[1].hour == 18


def test_refuses_days_without_trading_and_steps_back():
    holiday = date(2025, 12, 25)
    with pytest.raises(ValueError, match="not an XNYS session"):
        advance(holiday, 1)
    with pytest.raises(ValueError, match="not an XNYS session"):
        market_hours(holiday)
    with pytest.raises(ValueError, match="nonnegative"):
        advance(date(2025, 1, 2), -1)
