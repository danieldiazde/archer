"""The newest day without a closing price, as Yahoo sent it on December 22, 2026."""

from datetime import date, timedelta

import numpy as np
import pytest
from test_forecasts import DAY, PER_ASSET, evening, feed
from trading_days import window

from archer.data.daily import fill_last_close, validate
from archer.forecasts import daily
from archer.forecasts.log import ForecastLog
from archer.sessions import market_hours

SESSIONS = window(DAY, 300)
BELL = market_hours(SESSIONS[-1])[1]


def blank(names=("AAA",), sessions=SESSIONS):
    frames = feed(names, sessions)
    truth = {n: float(f["Close"].iloc[-1]) for n, f in frames.items()}
    for name, frame in frames.items():
        # The volatility index was complete that evening.
        if name != daily.VIX:
            frame.loc[frame.index[-1], ["Close", "Adj Close"]] = np.nan
    return frames, truth


def test_blank_close_takes_the_closing_quote():
    frames, truth = blank()
    with pytest.raises(ValueError, match="Close: 1 days, "):
        validate(frames["AAA"], SESSIONS)
    quote = lambda s: (truth[s], BELL + timedelta(seconds=1))  # noqa: E731
    assert fill_last_close(frames, SESSIONS, quote) == ["AAA"]
    assert frames["AAA"]["Close"].iloc[-1] == truth["AAA"]
    validate(frames["AAA"], SESSIONS)


@pytest.mark.parametrize(
    ("factor", "late"),
    [
        (1.0, timedelta(seconds=-1)),
        (1.0, timedelta(days=-1)),
        (1.0, timedelta(hours=17)),
        (1.2, timedelta(0)),
        (0.8, timedelta(0)),
        (np.nan, timedelta(0)),
    ],
)
def test_doubtful_quote_is_refused(factor, late):
    frames, truth = blank()
    quote = lambda s: (truth[s] * factor, BELL + late)  # noqa: E731
    assert fill_last_close(frames, SESSIONS, quote) == []
    assert np.isnan(frames["AAA"]["Close"].iloc[-1])


def test_only_a_blank_newest_close_is_filled():
    quote = lambda s: pytest.fail("No quote is needed.")  # noqa: E731
    whole = feed(("AAA",), SESSIONS)
    assert fill_last_close(whole, SESSIONS, quote) == []
    older, truth = blank()
    older["AAA"].iloc[-1] = whole["AAA"].iloc[-1]
    older["AAA"].loc[older["AAA"].index[-2], "Close"] = np.nan
    assert fill_last_close(older, SESSIONS, quote) == []
    empty, _ = blank()
    empty["AAA"].loc[empty["AAA"].index[-1], "Open"] = np.nan
    assert fill_last_close(empty, SESSIONS, quote) == []


def test_failing_quote_leaves_the_price_missing():
    frames, truth = blank(("AAA", "BBB"))

    def quote(symbol):
        if symbol == "AAA":
            raise KeyError("regularMarketTime")
        return truth[symbol], BELL

    assert fill_last_close(frames, SESSIONS, quote) == ["BBB"]


def test_evening_run_succeeds_and_marks_its_source(tmp_path, monkeypatch):
    truth = {}

    def partial(symbols, sessions):
        frames, found = blank(symbols, sessions)
        truth.update(found)
        return frames

    bell = market_hours(DAY)[1]
    monkeypatch.setattr(daily, "START", date(2017, 1, 3))
    monkeypatch.setattr(daily, "download", partial)
    monkeypatch.setattr(
        daily,
        "fill_last_close",
        lambda frames, sessions: fill_last_close(
            frames, sessions, lambda s: (truth[s], bell)
        ),
    )
    report = daily.run(tmp_path, clock=lambda: evening(DAY))
    assert (report["recorded"], report["failed"]) == (6 * PER_ASSET, 0)
    assert "SPY" in report["closing_quotes"]
    forecasts, _ = ForecastLog(tmp_path / "forecasts.sqlite").read()
    assert {f.body.evidence for f in forecasts} == {("closing-quote",)}
