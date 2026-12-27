"""The linear model of daily, weekly and monthly variance."""

import numpy as np
import pandas as pd
import pytest

from archer.models.har import HARForecaster


def series(values):
    return pd.Series(values, index=pd.bdate_range("2020-01-01", periods=len(values)))


def forecast(variance, horizon=5):
    return HARForecaster().forecast_as_of(
        variance=variance, as_of=variance.index[-1], horizon=horizon
    )


def test_recovers_an_exact_linear_relation():
    # Variance rises by the same step each day, so the mean of the next five days
    # is today plus three steps.
    variance = series(1e-6 * np.arange(1, 201))
    assert forecast(variance) == pytest.approx(203e-6, rel=1e-9)


def test_a_forecast_that_is_no_variance_is_refused():
    # The same straight line downwards points below zero after the last day.
    variance = series(1e-6 * np.arange(200, 0, -1))
    with pytest.raises(ValueError, match="Unsafe HAR variance"):
        forecast(variance)


def test_too_little_history_is_refused():
    with pytest.raises(ValueError, match="training dataset is empty"):
        forecast(series(np.full(26, 1e-4)))


def test_a_missing_value_on_the_day_is_refused():
    variance = series(1e-6 * np.arange(1, 201))
    variance.iloc[-2] = np.nan
    with pytest.raises(ValueError, match="missing values"):
        forecast(variance)
