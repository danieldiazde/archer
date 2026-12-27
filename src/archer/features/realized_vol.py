import numpy as np
import pandas as pd

_REQUIRED_COLUMNS = {"date", "open", "high", "low", "close", "adj_close"}


def _validate_ohlc(df: pd.DataFrame) -> None:
    """
    Validate that an OHLC frame is safe for realized-volatility estimation.

    We need:
    - required OHLC columns
    - parseable dates
    - no duplicate dates
    - strictly positive prices
    """
    if df.empty:
        raise ValueError("OHLC frame is empty.")

    missing_cols = _REQUIRED_COLUMNS - set(df.columns)

    if missing_cols:
        raise ValueError(f"Missing required OHLC columns: {sorted(missing_cols)}")

    dates = pd.to_datetime(df["date"], errors="coerce")

    if dates.isna().any():
        raise ValueError("OHLC frame contains unparseable dates.")

    if dates.duplicated().any():
        raise ValueError("OHLC frame contains duplicate dates.")

    price_cols = ["open", "high", "low", "close", "adj_close"]

    for col in price_cols:
        values = pd.to_numeric(df[col], errors="coerce")

        if values.isna().any():
            raise ValueError(f"Column {col!r} contains missing or non-numeric values.")

        if (values <= 0).any():
            raise ValueError(f"Column {col!r} must be strictly positive.")


def _adjust_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    """
    Scale O/H/L/C by adj_close / close so all signal estimators use adjusted bars.

    Example:
        raw close:      100 -> 50
        adj close:       50 -> 50

    The raw series looks like a fake -50% crash.
    The adjusted series correctly shows no economic move.
    """
    _validate_ohlc(df)

    work = df.copy()

    work["date"] = pd.to_datetime(work["date"], errors="raise")
    work = work.sort_values("date").reset_index(drop=True)

    factor = work["adj_close"] / work["close"]

    adjusted = work.copy()

    for col in ["open", "high", "low", "close"]:
        adjusted[col] = work[col] * factor

    adjusted["adj_close"] = work["adj_close"]

    return adjusted


def daily_variance(df: pd.DataFrame) -> pd.Series:
    """Daily variance, not annualized: the squared overnight gap plus the
    Garman-Klass estimate of the trading day from its open, high, low and close."""
    adjusted = _adjust_ohlc(df)

    open_ = adjusted["open"].astype(float)
    high = adjusted["high"].astype(float)
    low = adjusted["low"].astype(float)
    close = adjusted["close"].astype(float)

    overnight = np.log(open_ / close.shift(1))

    log_hl = np.log(high / low)
    log_co = np.log(close / open_)

    intraday_gk = 0.5 * log_hl**2 - (2.0 * np.log(2.0) - 1.0) * log_co**2

    variance = overnight**2 + intraday_gk
    variance.index = pd.DatetimeIndex(adjusted["date"])
    variance.name = "gk_total"
    return variance
