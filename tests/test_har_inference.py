"""A forecast made today uses only what was known today."""

import numpy as np
import pandas as pd
import pytest

from archer.models.har import HARForecaster


@pytest.fixture
def history():
    dates = pd.bdate_range("2020-01-01", periods=121)
    rng = np.random.default_rng(11)
    return dates, pd.Series(rng.uniform(0.00005, 0.0004, len(dates)), index=dates)


def forecast(variance, as_of):
    return HARForecaster().forecast_as_of(variance=variance, as_of=as_of, horizon=21)


def test_fit_uses_exactly_the_complete_labels(history):
    dates, variance = history
    values = variance.to_numpy()
    # By day 100, the days 22 to 79 (counted from 1) have a month of history behind
    # them and all 21 days after them.
    rows = [
        (1, values[t], values[t - 4 : t + 1].mean(), values[t - 21 : t + 1].mean())
        for t in range(21, 79)
    ]
    labels = [values[t + 1 : t + 22].mean() for t in range(21, 79)]
    beta = np.linalg.lstsq(np.array(rows), np.array(labels), rcond=None)[0]
    today = (1, values[99], values[95:100].mean(), values[78:100].mean())
    assert forecast(variance, dates[99]) == pytest.approx(np.dot(today, beta))


def test_later_sessions_change_nothing(history):
    dates, variance = history
    before = forecast(variance.iloc[:100], dates[99])
    variance.iloc[100:] = 1000
    assert forecast(variance, dates[99]) == before


def test_missing_origin_never_silently_uses_yesterday(history):
    dates, variance = history
    with pytest.raises(ValueError, match="as_of"):
        forecast(variance.iloc[:99], dates[99])
