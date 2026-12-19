"""Compare a forecast made today with a later historical replay."""

import numpy as np
import pandas as pd
import pytest

from archer.models.dataset import build_vol_dataset
from archer.models.fold import make_forecast_fold
from archer.models.har import HARForecaster


@pytest.fixture
def history():
    dates = pd.bdate_range("2020-01-01", periods=121)
    rng = np.random.default_rng(11)
    variance = pd.Series(rng.uniform(0.00005, 0.0004, len(dates)), index=dates)
    returns = pd.Series(rng.normal(0, 0.01, len(dates)), index=dates)
    return dates, variance, returns


@pytest.mark.parametrize("weekly,monthly", [(5, 22), (3, 12)])
def test_day_100_matches_later_replay_without_future_labels(history, weekly, monthly):
    dates, variance, returns = history
    today, cutoff = dates[99], dates[98]
    windows = dict(weekly_window=weekly, monthly_window=monthly)

    # Live input stops on day 100. Use yesterday's fit in both paths.
    live = HARForecaster().forecast_as_of(
        variance=variance.iloc[:100],
        returns=returns.iloc[:100],
        as_of=today,
        fit_cutoff=cutoff,
        **windows,
    )
    assert live.index.tolist() == [today]

    # On day 121 we can finally evaluate that same forecast.
    ds = build_vol_dataset(variance=variance, returns=returns, **windows)
    fold = make_forecast_fold(ds, cutoff=cutoff, test_end=today)
    replay = HARForecaster()
    replay.fit(ds, fold)
    pd.testing.assert_series_equal(live, replay.predict(ds, fold), check_freq=False)


def test_same_close_fit_uses_only_mature_labels(history):
    dates, variance, returns = history
    model = HARForecaster()
    args = dict(variance=variance, returns=returns, as_of=dates[99])
    before = model.forecast_as_of(**args)
    # Origins 22 through 79 have enough history and a completed 21-day label.
    assert model.result_.nobs == 58
    variance.iloc[100:] = 1000
    returns.iloc[100:] = -10
    pd.testing.assert_series_equal(
        before, model.forecast_as_of(**args), check_exact=True
    )


def test_missing_origin_never_silently_uses_yesterday(history):
    dates, variance, returns = history
    with pytest.raises(ValueError, match="as_of"):
        HARForecaster().forecast_as_of(
            variance=variance,
            returns=returns.iloc[:99],
            as_of=dates[99],
        )


def test_rejects_future_fit(history):
    dates, variance, returns = history
    with pytest.raises(ValueError, match="fit_cutoff"):
        HARForecaster().forecast_as_of(
            variance=variance,
            returns=returns,
            as_of=dates[99],
            fit_cutoff=dates[100],
        )
