from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from archer.analytics.dm import diebold_mariano


def test_dm_returns_exact_tie_for_identical_losses() -> None:
    idx = pd.bdate_range("2020-01-01", periods=300)

    losses = pd.Series(
        np.linspace(0.1, 0.5, len(idx)),
        index=idx,
        name="model_a",
    )

    result = diebold_mariano(
        loss_a=losses,
        loss_b=losses.rename("model_b"),
        horizon=21,
    )

    assert result.mean_loss_difference == 0.0
    assert result.statistic == 0.0
    assert result.p_value == 1.0
    assert result.maxlags == 20
    assert result.nobs == len(idx)


def test_dm_detects_clearly_dominant_model() -> None:
    rng = np.random.default_rng(42)
    idx = pd.bdate_range("2020-01-01", periods=1_000)

    loss_a = pd.Series(
        rng.gamma(
            shape=2.0,
            scale=0.05,
            size=len(idx),
        ),
        index=idx,
        name="model_a",
    )

    # Model B has systematically higher loss, with enough variation to
    # avoid a degenerate zero-variance differential.
    loss_b = pd.Series(
        loss_a.to_numpy()
        + 0.03
        + rng.normal(
            loc=0.0,
            scale=0.005,
            size=len(idx),
        ),
        index=idx,
        name="model_b",
    )

    result = diebold_mariano(
        loss_a=loss_a,
        loss_b=loss_b,
        horizon=21,
    )

    # d_t = loss_a - loss_b:
    # negative means model A has lower loss.
    assert result.mean_loss_difference < 0.0
    assert result.statistic < 0.0
    assert result.p_value < 0.001


def test_dm_by_hand() -> None:
    # The differences 1, 2, 3 and 6 have the mean 3. Around it: -2, -1, 0 and 3.
    # Variance 14 / 4 = 3.5, first autocovariance 2 / 4 = 0.5 with the weight 1 / 2,
    # so 3.5 + 2 * 0.5 * 0.5 = 4 in the long run and a standard error of sqrt(4 / 4).
    # The correction for four values and two steps is sqrt(1.5 / 4).
    zero = pd.Series([0.0, 0.0, 0.0, 0.0])
    found = diebold_mariano(
        loss_a=pd.Series([1.0, 2.0, 3.0, 6.0]), loss_b=zero, horizon=2
    )
    assert found.statistic == pytest.approx(3 * math.sqrt(0.375))
    # Student's distribution with three degrees of freedom has a closed form.
    x = found.statistic / math.sqrt(3)
    below = 0.5 + (x / (1 + x**2) + math.atan(x)) / math.pi
    assert found.p_value == pytest.approx(2 * (1 - below))
    assert found.p_value == pytest.approx(0.1635, abs=1e-4)


def test_dm_reversing_models_reverses_statistic() -> None:
    rng = np.random.default_rng(42)
    idx = pd.bdate_range("2020-01-01", periods=500)

    loss_a = pd.Series(
        rng.uniform(0.05, 0.20, size=len(idx)),
        index=idx,
        name="model_a",
    )

    loss_b = pd.Series(
        loss_a.to_numpy()
        + rng.normal(
            loc=0.01,
            scale=0.01,
            size=len(idx),
        ),
        index=idx,
        name="model_b",
    )

    ab = diebold_mariano(
        loss_a=loss_a,
        loss_b=loss_b,
        horizon=10,
    )

    ba = diebold_mariano(
        loss_a=loss_b,
        loss_b=loss_a,
        horizon=10,
    )

    assert np.isclose(
        ab.mean_loss_difference,
        -ba.mean_loss_difference,
    )

    assert np.isclose(
        ab.statistic,
        -ba.statistic,
    )

    assert np.isclose(
        ab.p_value,
        ba.p_value,
    )


def test_dm_uses_horizon_minus_one_hac_lags() -> None:
    rng = np.random.default_rng(42)
    idx = pd.bdate_range("2020-01-01", periods=300)

    loss_a = pd.Series(
        rng.uniform(0.05, 0.20, size=len(idx)),
        index=idx,
        name="model_a",
    )

    loss_b = pd.Series(
        rng.uniform(0.05, 0.20, size=len(idx)),
        index=idx,
        name="model_b",
    )

    result = diebold_mariano(
        loss_a=loss_a,
        loss_b=loss_b,
        horizon=7,
    )

    assert result.maxlags == 6


def test_dm_rejects_misaligned_indexes() -> None:
    loss_a = pd.Series(
        [0.1, 0.2, 0.3],
        index=pd.bdate_range(
            "2020-01-01",
            periods=3,
        ),
    )

    loss_b = pd.Series(
        [0.1, 0.2, 0.3],
        index=pd.bdate_range(
            "2020-01-02",
            periods=3,
        ),
    )

    with pytest.raises(
        ValueError,
        match="indexes must match",
    ):
        diebold_mariano(
            loss_a=loss_a,
            loss_b=loss_b,
            horizon=1,
        )
