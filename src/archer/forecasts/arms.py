"""Quantitative arms. Each answers one question from history up to the as_of close."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..features.realized_vol import daily_variance
from ..models.dataset import DEFAULT_MONTHLY_WINDOW
from ..models.har import HARForecaster
from ..models.log_har import LogHARForecaster
from .log import Question, Target


@dataclass(frozen=True)
class History:
    """Completed sessions for one asset, on split and distribution adjusted prices."""

    open: pd.Series
    close: pd.Series
    variance: pd.Series
    implied: pd.Series
    latest: dict[str, float]

    @classmethod
    def build(cls, frame: pd.DataFrame, implied: pd.Series) -> History:
        """Take one provider frame with Open, High, Low, Close and Adj Close."""
        table = frame.rename(columns=lambda c: c.lower().replace(" ", "_"))
        table = table.rename_axis("date").reset_index()
        variance = daily_variance(table, "gk_total")
        factor = frame["Adj Close"] / frame["Close"]
        prices = ["open", "high", "low", "close", "adj_close"]
        latest = {key: float(table[key].iloc[-1]) for key in prices}
        if len(implied):
            latest["implied"] = float(implied.iloc[-1])
        return cls(
            open=frame["Open"] * factor,
            close=frame["Adj Close"],
            variance=variance.iloc[1:],
            implied=implied,
            latest=latest,
        )

    def outcome(self, question: Question) -> float:
        """Measure what happened. Fail if any session in the window is missing."""
        if question.target == "variance":
            days = self.variance.index
        else:
            days = self.close.index
        origin = pd.Timestamp(question.as_of)
        last = pd.Timestamp(question.last_session)
        window = days[(days > origin) & (days <= last)]
        if len(window) != question.horizon or window[-1] != last:
            raise ValueError("Incomplete outcome window.")
        if question.target == "variance":
            return float(self.variance.loc[window].mean())
        return float(np.log(self.close.loc[last] / self.open.loc[window[0]]))


def _returns(h: History) -> pd.Series:
    return np.log(h.close).diff().iloc[1:]


def naive(h: History, as_of: pd.Timestamp, horizon: int) -> float:
    window = h.variance.loc[:as_of].iloc[-DEFAULT_MONTHLY_WINDOW:]
    if len(window) < DEFAULT_MONTHLY_WINDOW:
        raise ValueError("Need 22 sessions.")
    return float(window.mean())


def har(h: History, as_of: pd.Timestamp, horizon: int) -> float:
    model = HARForecaster()
    forecast = model.forecast_as_of(
        variance=h.variance, returns=_returns(h), as_of=as_of, horizon=horizon
    )
    return float(forecast.iloc[0])


def log_har(h: History, as_of: pd.Timestamp, horizon: int) -> float:
    return LogHARForecaster().forecast_as_of(
        variance=h.variance, returns=_returns(h), as_of=as_of, horizon=horizon
    )


def log_har_vix(h: History, as_of: pd.Timestamp, horizon: int) -> float:
    return LogHARForecaster(implied=h.implied).forecast_as_of(
        variance=h.variance, returns=_returns(h), as_of=as_of, horizon=horizon
    )


def _past_windows(h: History, as_of: pd.Timestamp, horizon: int) -> pd.Series:
    """Open-to-close returns of every window already complete, by its as_of session."""
    opens, closes = np.log(h.open.loc[:as_of]), np.log(h.close.loc[:as_of])
    return (closes.shift(-horizon) - opens.shift(-1)).dropna()


def drift(h: History, as_of: pd.Timestamp, horizon: int) -> float:
    """Assume the future pays the past average. The bar for any directional idea."""
    past = _past_windows(h, as_of, horizon)
    if len(past) < 252:
        raise ValueError("Need 252 completed windows.")
    return float(past.mean())


def momentum(h: History, as_of: pd.Timestamp, horizon: int) -> float:
    """Regress later returns on the trailing year, scaled by its volatility."""
    closes = np.log(h.close.loc[:as_of])
    signal = closes.diff(252) / (closes.diff().rolling(252).std() * np.sqrt(252))
    past = _past_windows(h, as_of, horizon)
    data = pd.DataFrame({"x": signal, "y": past}).dropna()
    if len(data) < 252 or not np.isfinite(signal.loc[as_of]):
        raise ValueError("Need 252 completed windows after a one-year warm-up.")
    slope, intercept = np.polyfit(data.x, data.y, 1)
    return float(intercept + slope * signal.loc[as_of])


Arm = Callable[[History, pd.Timestamp, int], float]
# Change the version whenever an arm would answer differently. Old rows stay as they are.
ARMS: dict[Target, dict[tuple[str, str], Arm]] = {
    "variance": {
        ("naive", "1"): naive,
        ("har", "1"): har,
        ("log_har", "1"): log_har,
        ("log_har_vix", "1"): log_har_vix,
    },
    "return": {
        ("drift", "1"): drift,
        ("momentum", "1"): momentum,
    },
}
