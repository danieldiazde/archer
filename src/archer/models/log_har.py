"""HAR in logarithms, optionally with an option-implied variance."""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .dataset import VolDataset, add_vol_targets, build_har_inputs
from .fold import ForecastFold

# A quiet day can have an estimated variance of zero, which has no logarithm.
FLOOR = 1e-8


@dataclass(slots=True)
class LogHARForecaster:
    """Fit log variance by least squares, then correct the level.

    Logs keep forecasts positive and stop one crash from dominating the fit. The
    exponential of a mean log is too low on average, so predictions are multiplied by
    the mean ratio of realized to fitted variance in the training rows. That is the
    scale with the lowest QLIKE in sample.
    """

    implied: pd.Series | None = None
    coefficients_: np.ndarray | None = field(default=None, init=False)
    scale_: float | None = field(default=None, init=False)

    @property
    def name(self) -> str:
        return "log_har" if self.implied is None else "log_har_vix"

    def _design(self, features: pd.DataFrame) -> np.ndarray:
        columns = [features[key] for key in ("har_d", "har_w", "har_m")]
        if self.implied is not None:
            # Reindexing leaves a gap for a missing date. Never fill it from another day.
            columns.append(self.implied.reindex(features.index))
        raw = np.column_stack([c.to_numpy(dtype=float) for c in columns])
        if not np.isfinite(raw).all() or (raw < 0).any():
            raise ValueError("Missing or invalid volatility inputs.")
        return np.column_stack([np.ones(len(raw)), np.log(np.maximum(raw, FLOOR))])

    def fit_supervised(self, train: VolDataset) -> None:
        design = self._design(train.X)
        target = np.maximum(train.y.to_numpy(dtype=float), FLOOR)
        if len(target) < 252:
            raise ValueError("Need at least 252 training rows.")
        self.coefficients_ = np.linalg.lstsq(design, np.log(target), rcond=None)[0]
        self.scale_ = float(np.mean(target / np.exp(design @ self.coefficients_)))

    def fit(self, ds: VolDataset, fold: ForecastFold) -> None:
        self.fit_supervised(fold.train_dataset(ds))

    def _score(self, features: pd.DataFrame) -> pd.Series:
        if self.coefficients_ is None or self.scale_ is None:
            raise RuntimeError("Fit before predicting.")
        values = self.scale_ * np.exp(self._design(features) @ self.coefficients_)
        return pd.Series(values, index=features.index, name=self.name)

    def predict(self, ds: VolDataset, fold: ForecastFold) -> pd.Series:
        return self._score(fold.test_dataset(ds).X)

    def forecast_as_of(
        self,
        *,
        variance: pd.Series,
        returns: pd.Series,
        as_of: pd.Timestamp,
        horizon: int,
    ) -> float:
        """Refit on labels complete by the as_of close and score that session."""
        inputs = build_har_inputs(variance=variance, returns=returns, as_of=as_of)
        self.fit_supervised(add_vol_targets(inputs, horizon=horizon))
        return float(self._score(inputs.loc[[as_of]]).iloc[0])
