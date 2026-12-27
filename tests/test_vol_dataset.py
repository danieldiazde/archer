import numpy as np
import pandas as pd
import pytest

from archer.models.dataset import add_vol_targets, build_har_inputs

DATES = pd.bdate_range("2020-01-01", periods=100)
VARIANCE = pd.Series(np.arange(100, dtype=float), index=DATES)


def dataset(as_of=DATES[-1], horizon=21):
    inputs = build_har_inputs(variance=VARIANCE, as_of=as_of)
    return add_vol_targets(inputs, horizon=horizon)


def test_features_look_back_and_targets_look_forward() -> None:
    ds = dataset()
    t = 30.0

    assert ds.X.loc[DATES[30], "har_d"] == t
    assert ds.X.loc[DATES[30], "har_w"] == t - 2.0
    assert ds.X.loc[DATES[30], "har_m"] == t - 10.5
    # mean(t + 1, ..., t + 21) = t + 11
    assert ds.y.loc[DATES[30]] == t + 11.0
    assert ds.X.index.equals(ds.y.index)


def test_drops_rows_without_full_history_or_full_target() -> None:
    ds = dataset()
    # A 22-day trailing average first exists at position 21, and the last row
    # still needs 21 later days.
    assert ds.X.index.min() == DATES[21]
    assert ds.X.index.max() == DATES[-22]


def test_no_label_reaches_past_the_as_of_session() -> None:
    ds = dataset(as_of=DATES[80], horizon=10)
    assert ds.X.index.max() == DATES[70]
    assert ds.y.iloc[-1] == VARIANCE.iloc[71:81].mean()


def test_refuses_a_repeated_date_and_a_horizon_of_zero() -> None:
    twice = pd.concat([VARIANCE, VARIANCE.iloc[[5]]])
    with pytest.raises(ValueError, match="duplicate"):
        build_har_inputs(variance=twice, as_of=DATES[-1])
    with pytest.raises(ValueError, match="horizon"):
        dataset(horizon=0)
