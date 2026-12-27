from dataclasses import dataclass

import pandas as pd

DEFAULT_WEEKLY_WINDOW = 5
DEFAULT_MONTHLY_WINDOW = 22


@dataclass(frozen=True, slots=True)
class VolDataset:
    """Features known by each feature date t, and the mean daily variance of the
    ``horizon`` sessions after it."""

    X: pd.DataFrame
    y: pd.Series


def build_har_inputs(*, variance: pd.Series, as_of: pd.Timestamp) -> pd.DataFrame:
    """Compute trailing features up to the as_of session, without future labels.

    Keep warm-up rows so target windows count original observations. A missing
    as_of session must never silently fall back to an older one.
    """
    variance = variance.copy()
    variance.index = pd.to_datetime(variance.index)
    variance = variance.loc[variance.index <= as_of]
    if as_of not in variance.index:
        raise ValueError("Missing observations for the requested as_of session.")
    variance = variance.sort_index()
    if variance.index.has_duplicates:
        raise ValueError("variance index contains duplicate dates.")
    variance = variance.astype(float)

    X = pd.DataFrame(index=variance.index)
    X["har_d"] = variance
    for name, window in (
        ("har_w", DEFAULT_WEEKLY_WINDOW),
        ("har_m", DEFAULT_MONTHLY_WINDOW),
    ):
        X[name] = variance.rolling(window=window, min_periods=window).mean()
    return X


def add_vol_targets(inputs: pd.DataFrame, *, horizon: int) -> VolDataset:
    """Attach forward labels, mean(v_{t+1}, ..., v_{t+horizon}), to the features.

    Rows without enough history or a complete future window are dropped, not filled.
    """
    if horizon < 1:
        raise ValueError("horizon must be at least 1.")
    y = (
        inputs["har_d"]
        .rolling(window=horizon, min_periods=horizon)
        .mean()
        .shift(-horizon)
    )
    y.name = f"future_mean_variance_{horizon}"
    panel = inputs.join(y).dropna()
    return VolDataset(X=panel[["har_d", "har_w", "har_m"]], y=panel[y.name])
