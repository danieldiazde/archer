from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm

from .dataset import (
    DEFAULT_HORIZON,
    DEFAULT_MONTHLY_WINDOW,
    DEFAULT_WEEKLY_WINDOW,
    VolDataset,
    add_vol_targets,
    build_har_inputs,
)
from .fold import ForecastFold


@dataclass
class HARForecaster:
    """
    HAR-RV volatility forecaster.

    Fits:

        y_t = beta_0
              + beta_d * har_d(t)
              + beta_w * har_w(t)
              + beta_m * har_m(t)
              + error_t

    Forecasts are expressed in daily variance units.

    The model receives the complete dataset and a ForecastFold:

        fit:
            Uses only supervised rows whose target windows end by the
            fold cutoff.

        predict:
            Produces forecasts for feature dates strictly after the
            fold cutoff.
    """

    name: str = "har"
    epsilon: float = 1e-12
    hac_lags: int = 21
    feature_names: tuple[str, str, str] = (
        "har_d",
        "har_w",
        "har_m",
    )

    result_: Any | None = field(
        default=None,
        init=False,
        repr=False,
    )

    def fit(
        self,
        ds: VolDataset,
        fold: ForecastFold,
    ) -> None:
        """
        Fit OLS using the fold's leakage-safe supervised training rows.

        HAC/Newey-West covariance changes standard errors and inference,
        not coefficient estimates or point forecasts.
        """
        self.fit_supervised(fold.train_dataset(ds))

    def forecast_as_of(
        self,
        *,
        variance: pd.Series,
        returns: pd.Series,
        as_of: pd.Timestamp | str,
        fit_cutoff: pd.Timestamp | str | None = None,
        horizon: int = DEFAULT_HORIZON,
        weekly_window: int = DEFAULT_WEEKLY_WINDOW,
        monthly_window: int = DEFAULT_MONTHLY_WINDOW,
    ) -> pd.Series:
        """Refit and score one completed session without its future label.

        The fit uses labels known by the close of fit_cutoff (default as_of).
        Pass the previous refit date to reproduce a walk-forward forecast.
        """
        origin = pd.Timestamp(as_of)
        cutoff = origin if fit_cutoff is None else pd.Timestamp(fit_cutoff)
        if cutoff > origin:
            raise ValueError("fit_cutoff must not be later than as_of.")

        inputs = build_har_inputs(
            variance=variance,
            returns=returns,
            as_of=origin,
            weekly_window=weekly_window,
            monthly_window=monthly_window,
        )
        # Truncate before attaching labels, so no label can cross the cutoff.
        train = add_vol_targets(inputs.loc[:cutoff], horizon=horizon)
        self.fit_supervised(train)
        if self.result_ is None:
            raise RuntimeError("HAR fit missing.")
        return self.predict_from_coefficients(
            inputs.loc[[origin]], self.result_.params, for_decision=True
        )

    def fit_supervised(self, train_ds: VolDataset) -> pd.Series:
        """Fit eligible rows and return named coefficients for point forecasts."""
        self._validate_training_dataset(train_ds)

        X = train_ds.X.loc[:, list(self.feature_names)].astype(float)
        y = train_ds.y.astype(float)

        X_with_constant = sm.add_constant(
            X,
            has_constant="add",
        )

        model = sm.OLS(
            y,
            X_with_constant,
            missing="raise",
        )

        maxlags = min(
            self.hac_lags,
            len(train_ds.X) - 1,
        )

        self.result_ = model.fit(
            cov_type="HAC",
            cov_kwds={"maxlags": maxlags},
        )

        return self.result_.params.copy()

    def predict(
        self,
        ds: VolDataset,
        fold: ForecastFold,
    ) -> pd.Series:
        """
        Predict future average daily variance for the fold's test origins.
        """
        return self._predict_features(fold.test_dataset(ds).X)

    def _predict_features(self, features: pd.DataFrame) -> pd.Series:
        if self.result_ is None:
            raise RuntimeError("HARForecaster is not fitted.")

        return self.predict_from_coefficients(features, self.result_.params)

    def predict_from_coefficients(
        self,
        features: pd.DataFrame,
        coefficients: pd.Series,
        *,
        for_decision: bool = False,
    ) -> pd.Series:
        """Score fresh features with the intercept and slopes from a prior fit."""
        self._validate_prediction_features(features)

        X = features.loc[:, list(self.feature_names)].astype(float)

        X_with_constant = sm.add_constant(
            X,
            has_constant="add",
        )

        if set(coefficients.index) != set(X_with_constant.columns):
            raise ValueError("Unexpected HAR coefficients.")
        raw_prediction = X_with_constant @ coefficients

        prediction = pd.Series(
            raw_prediction,
            index=features.index,
            name=self.name,
            dtype=float,
        )

        if for_decision:
            invalid = ~np.isfinite(prediction) | (prediction <= self.epsilon)
            if invalid.any():
                first = prediction[invalid].index[0]
                raise ValueError(
                    f"Unsafe HAR variance at {first}: {prediction.loc[first]!r}"
                )
            return prediction
        # Historical QLIKE evaluation retains its numerical convention.
        return prediction.clip(lower=self.epsilon)

    def _validate_training_dataset(
        self,
        ds: VolDataset,
    ) -> None:
        if ds.X.empty:
            raise ValueError("HAR training dataset is empty.")

        if not ds.X.index.equals(ds.y.index):
            raise ValueError("HAR training X and y indexes are not aligned.")

        self._validate_prediction_features(ds.X)

        if ds.y.isna().any():
            raise ValueError("HAR training target contains missing values.")

        if not pd.api.types.is_numeric_dtype(ds.y):
            raise ValueError("HAR training target must be numeric.")

    def _validate_prediction_features(
        self,
        X: pd.DataFrame,
    ) -> None:
        if X.empty:
            raise ValueError("HAR prediction dataset is empty.")

        missing = [
            feature
            for feature in self.feature_names
            if feature not in X.columns
        ]

        if missing:
            raise ValueError(
                f"HAR dataset is missing required features: {missing}"
            )

        features = X.loc[:, list(self.feature_names)]

        if features.isna().any().any():
            raise ValueError("HAR features contain missing values.")

        non_numeric = [
            column
            for column in features.columns
            if not pd.api.types.is_numeric_dtype(features[column])
        ]

        if non_numeric:
            raise ValueError(
                f"HAR features must be numeric: {non_numeric}"
            )