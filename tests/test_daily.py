"""Synthetic feeds only. No network, keys or provider data in CI."""

from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from archer.data import daily

START = date(2024, 1, 2)
NOW = datetime(2025, 2, 3, 23, tzinfo=UTC)


@pytest.fixture(scope="module")
def dates():
    return daily.completed_sessions(START, NOW)


@pytest.fixture
def tape(dates):
    close = pd.Series(
        [100 + i * 0.01 for i in range(len(dates))], index=pd.DatetimeIndex(dates)
    )
    return pd.DataFrame(
        {
            "Open": close,
            "High": close,
            "Low": close,
            "Close": close,
            "Adj Close": close,
            "Volume": 200000,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        }
    )


def test_early_close_holiday_and_weekend():
    before = datetime(2025, 11, 28, 17, 59, tzinfo=UTC)
    after = before + timedelta(minutes=1)
    start = date(2025, 11, 26)
    assert daily.completed_sessions(start, before) == (start,)
    assert daily.completed_sessions(start, after) == (start, date(2025, 11, 28))
    assert daily.completed_sessions(
        start, after + timedelta(days=2)
    ) == daily.completed_sessions(start, after)
    with pytest.raises(ValueError):
        daily.completed_sessions(start, before.replace(tzinfo=None))


def test_yahoo_options(monkeypatch, tape, dates):
    def provider(batch, **kwargs):
        assert batch == ["A", "B"]
        assert kwargs["end"] == "2025-02-04"
        assert kwargs["start"] == "2024-01-02"
        assert kwargs["auto_adjust"] is False and kwargs["actions"] is True
        assert kwargs["keepna"] is True and kwargs["interval"] == "1d"
        return pd.concat({"B": tape}, axis=1)

    monkeypatch.setattr(daily.yf, "download", provider)
    frames = daily.download(("A", "B"), dates)
    assert set(frames) == {"B"}
    pd.testing.assert_frame_equal(frames["B"], tape)


@pytest.mark.parametrize(
    "error",
    [
        "late",
        "hole",
        "duplicate",
        "volume",
        "bad_open",
        "missing",
        "nan",
        "action",
        "adjustment",
    ],
)
def test_quality_errors(error, tape, dates):
    if error == "late":
        tape = tape.iloc[:-1]
    if error == "hole":
        tape = tape.drop(tape.index[5])
    if error == "duplicate":
        tape = pd.concat([tape, tape.iloc[-1:]])
    if error == "volume":
        tape.loc[tape.index[-1], "Volume"] = 0
    if error == "bad_open":
        tape.loc[tape.index[0], "Open"] = 200
    if error == "missing":
        tape = tape.drop(columns="Dividends")
    if error == "nan":
        tape.loc[tape.index[0], "Adj Close"] = float("nan")
    if error == "action":
        tape.loc[tape.index[3], "Stock Splits"] = -1
    if error == "adjustment":
        tape.loc[tape.index[3], "Dividends"] = 1
    with pytest.raises(ValueError):
        daily.validate(tape, dates)


def test_adjustments_must_match_the_cash_paid(tape, dates):
    tape.loc[tape.index[23], "Stock Splits"] = 2.0
    tape.loc[tape.index[-1], "Dividends"] = 1.0
    tape["Capital Gains"] = 0.0
    tape.loc[tape.index[-1], "Capital Gains"] = 0.5
    tape.loc[tape.index[:-1], "Adj Close"] *= 1 - 1.5 / tape.Close.iloc[-2]
    daily.validate(tape, dates)
    # Capital gains are cash too. Without them the adjustment no longer fits.
    with pytest.raises(ValueError, match="distribution"):
        daily.validate(tape.drop(columns="Capital Gains"), dates)


def test_liquidity_threshold_uses_last_20_sessions(tape, dates):
    tape.loc[tape.index[:-20], "Volume"] = 99999999
    tape.loc[tape.index[-20:], "Volume"] = 5000
    tape.loc[tape.index[-1], "Volume"] = 99999999
    assert daily.validate(tape, dates) == pytest.approx(
        5000 * tape.Close.tail(20).median()
    )
