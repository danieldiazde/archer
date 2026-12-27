import numpy as np
import pandas as pd
import statsmodels.api as sm

from .dataset import VolDataset, add_vol_targets, build_har_inputs

FEATURES = ["har_d", "har_w", "har_m"]
# A forecast at or below this is no variance estimate.
EPSILON = 1e-12


class HARForecaster:
    """Ordinary least squares of future variance on its daily, weekly and monthly
    means (HAR-RV). Forecasts are in daily variance units."""

    def forecast_as_of(
        self,
        *,
        variance: pd.Series,
        as_of: pd.Timestamp,
        horizon: int,
    ) -> float:
        """Refit on labels complete by the as_of close and score that session."""
        inputs = build_har_inputs(variance=variance, as_of=as_of)
        # The inputs end at as_of, so no label can use a later session.
        coefficients = self._fit(add_vol_targets(inputs, horizon=horizon))

        X = self._design(inputs.loc[[as_of]])
        prediction = float((X @ coefficients).iloc[0])
        if not np.isfinite(prediction) or prediction <= EPSILON:
            raise ValueError(f"Unsafe HAR variance at {as_of}: {prediction!r}")
        return prediction

    def _fit(self, train: VolDataset) -> pd.Series:
        if train.X.empty:
            raise ValueError("HAR training dataset is empty.")
        return sm.OLS(train.y, self._design(train.X), missing="raise").fit().params

    def _design(self, features: pd.DataFrame) -> pd.DataFrame:
        """The features with an intercept column. Refuse missing values."""
        X = features.loc[:, FEATURES].astype(float)
        if X.isna().any().any():
            raise ValueError("HAR features contain missing values.")
        return sm.add_constant(X, has_constant="add")
