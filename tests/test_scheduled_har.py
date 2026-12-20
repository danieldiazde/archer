"""Verify that separate daily calls reproduce Archer's walk-forward schedule."""

import json
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from statsmodels.api import OLS

from archer.models.dataset import build_vol_dataset
from archer.models.fold import make_expanding_folds
from archer.models.har import HARForecaster
from archer.models.scheduled_har import scheduled_har_forecast


@pytest.fixture
def inputs(tmp_path):
    # Remove sessions so counting weekdays or elapsed days gives a wrong schedule.
    dates = pd.bdate_range("2020-01-01", periods=170).delete([102, 113, 120])
    rng = np.random.default_rng(18)
    return dict(
        variance=pd.Series(rng.uniform(0.00005, 0.0004, len(dates)), index=dates),
        returns=pd.Series(rng.normal(0, 0.01, len(dates)), index=dates),
        first_cutoff=dates[99],
        state_dir=tmp_path,
    )


def test_reuse_and_refit_match_expanding_folds(inputs):
    dates = inputs["variance"].index
    ds = build_vol_dataset(variance=inputs["variance"], returns=inputs["returns"])
    folds = make_expanding_folds(ds, first_cutoff=dates[99], final_test_end=dates[142])
    expected = []
    for fold in folds:
        model = HARForecaster()
        model.fit(ds, fold)
        expected.append(model.predict(ds, fold))

    with patch("statsmodels.api.OLS.fit", autospec=True, side_effect=OLS.fit) as fit:
        forecasts = []
        for i, origin in enumerate(dates[100:143]):
            forecasts.append(scheduled_har_forecast(as_of=origin, **inputs))
            assert fit.call_count == 1 + i // 21
    pd.testing.assert_series_equal(
        pd.concat(forecasts),
        pd.concat(expected),
        check_freq=False,
        rtol=1e-12,
        atol=1e-15,
    )
    assert len(list(inputs["state_dir"].glob("*.json"))) == 3


def test_reruns_and_skips_use_the_original_anchor(inputs):
    dates = inputs["variance"].index
    initial = scheduled_har_forecast(as_of=dates[100], **inputs)
    # Jump past the first refit and verify the cutoff is still session 121.
    after_gap = scheduled_har_forecast(as_of=dates[137], **inputs)
    expected = HARForecaster().forecast_as_of(
        variance=inputs["variance"],
        returns=inputs["returns"],
        as_of=dates[137],
        fit_cutoff=dates[120],
    )
    pd.testing.assert_series_equal(after_gap, expected)
    with patch("statsmodels.api.OLS.fit", side_effect=AssertionError("unexpected fit")):
        inputs["variance"].iloc[101:] = 1.0
        pd.testing.assert_series_equal(
            initial, scheduled_har_forecast(as_of=dates[100], **inputs)
        )


def test_incompatible_or_corrupt_state_is_rejected(inputs):
    origin = inputs["variance"].index[100]
    scheduled_har_forecast(as_of=origin, **inputs)
    path = next(inputs["state_dir"].glob("*.json"))
    state = json.loads(path.read_text())
    state["coefficients"].pop("har_w")
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="coefficients"):
        scheduled_har_forecast(as_of=origin, **inputs)


def test_revised_fit_history_rejected(inputs):
    origin = inputs["variance"].index[100]
    scheduled_har_forecast(as_of=origin, **inputs)
    inputs["variance"].iloc[59] *= 2
    with pytest.raises(ValueError, match="metadata"):
        scheduled_har_forecast(as_of=origin, **inputs)


def test_origin_must_follow_anchor(inputs):
    with pytest.raises(ValueError, match="first_cutoff"):
        scheduled_har_forecast(as_of=inputs["first_cutoff"], **inputs)


def test_changed_window_cannot_reuse_old_fit(inputs):
    origin = inputs["variance"].index[100]
    scheduled_har_forecast(as_of=origin, **inputs)
    with pytest.raises(ValueError, match="metadata"):
        scheduled_har_forecast(as_of=origin, monthly_window=21, **inputs)


@pytest.mark.parametrize("invalid", [-0.00005228, 0, 1e-12])
def test_invalid_variance_blocks_paper_decisions_without_changing_historical_loss(
    inputs, invalid
):
    origin = inputs["variance"].index[100]
    scheduled_har_forecast(as_of=origin, **inputs)
    file = next(inputs["state_dir"].glob("*.json"))
    state = json.loads(file.read_text())
    coefficients = {k: invalid if k == "const" else 0.0 for k in state["coefficients"]}
    state["coefficients"] = coefficients
    file.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="Unsafe HAR variance"):
        scheduled_har_forecast(as_of=origin, **inputs)
    features = pd.DataFrame({"har_d": [0.001], "har_w": [0.001], "har_m": [0.001]})
    assert (
        HARForecaster()
        .predict_from_coefficients(features, pd.Series(coefficients))
        .iloc[0]
        == 1e-12
    )
