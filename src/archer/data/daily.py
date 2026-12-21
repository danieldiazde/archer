"""End-of-day Yahoo research data in split-adjusted share units."""

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pandas_market_calendars as calendars  # type: ignore[import-untyped]
import yfinance as yf  # type: ignore[import-untyped]

from ..ledger import Bar

FIELDS = (
    "Open",
    "High",
    "Low",
    "Close",
    "Adj Close",
    "Volume",
    "Dividends",
    "Stock Splits",
)
OPTIONAL = "Capital Gains"


def completed_sessions(start: date, now: datetime) -> tuple[date, ...]:
    if now.utcoffset() is None:
        raise ValueError("Use an aware observation time.")
    local = now.astimezone(ZoneInfo("America/New_York"))
    if start > local.date():
        raise ValueError("Start is in the future.")
    schedule = calendars.get_calendar("XNYS").schedule(start, local.date())
    return tuple(schedule.index[schedule.market_close <= now].date)


def download(
    symbols: Sequence[str], sessions: tuple[date, ...]
) -> dict[str, pd.DataFrame]:
    """Keep each symbol separate. A partial provider response never defines membership."""
    result: dict[str, pd.DataFrame] = {}
    for start in range(0, len(symbols), 6):
        batch = list(symbols[start : start + 6])
        data = yf.download(
            batch,
            start=sessions[0].isoformat(),
            end=(sessions[-1] + timedelta(days=1)).isoformat(),
            interval="1d",
            auto_adjust=False,
            actions=True,
            keepna=True,
            progress=False,
            threads=3,
            group_by="ticker",
            multi_level_index=True,
            timeout=15,
        )
        if data is None or data.empty:
            continue
        for symbol in batch:
            if symbol in data.columns.get_level_values(0):
                result[symbol] = data[symbol].copy()
    return result


def validate(frame: pd.DataFrame, sessions: tuple[date, ...]) -> float:
    """Reject holes, duplicate dates, bad prices and inconsistent distribution adjustments."""
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is not None:
        raise ValueError("Expected timezone-naive exchange dates.")
    if not frame.index.equals(pd.DatetimeIndex(sessions).as_unit(frame.index.unit)):
        raise ValueError("Missing, stale, duplicated or unexpected sessions.")
    if not frame.columns.is_unique or not set(FIELDS).issubset(frame.columns):
        raise ValueError("Missing or duplicate market fields.")
    fields = [*FIELDS] + ([OPTIONAL] if OPTIONAL in frame else [])
    for key in fields:
        col = frame[key]
        if (
            col.dtype.kind not in "iuf"
            or not np.isfinite(col.to_numpy(dtype=float)).all()
        ):
            raise ValueError(f"Missing or invalid {key}.")
    if (frame[list(FIELDS[:6])] <= 0).any().any():
        raise ValueError("Prices and volume must be positive.")
    if (frame[fields[6:]] < 0).any().any():
        raise ValueError("Negative action.")
    ends = frame[["Open", "Close"]]
    if ((frame.Low > ends.min(axis=1)) | (frame.High < ends.max(axis=1))).any():
        raise ValueError("Inconsistent OHLC.")
    # On Yahoo's split-adjusted scale the change in adjustment factor should
    # reflect the distribution relative to the previous closing price.
    distribution = frame.Dividends + frame.get(OPTIONAL, 0.0)
    factor = frame["Adj Close"] / frame.Close
    error = 1 - factor.shift(1) / factor - distribution / frame.Close.shift(1)
    if (error.iloc[1:].abs() > 0.0001).any():
        raise ValueError("Price adjustment and cash distribution differ by over 1 bp.")
    if len(frame) < 253:
        raise ValueError("Need 253 closes for portfolio signals.")
    median = float(
        (frame.Close.tail(20).astype(float) * frame.Volume.tail(20)).median()
    )
    if not isfinite(median):
        raise ValueError("Invalid traded value.")
    return median


def to_bars(symbol: str, frame: pd.DataFrame) -> list[Bar]:
    """Yahoo OHLC already incorporates splits. Credit distributions exactly once."""
    return [
        Bar(
            asset=symbol,
            session=d.date(),
            open=float(op),
            close=float(cl),
            dividend_per_old_share=float(div),
        )
        for d, op, cl, div in zip(
            frame.index,
            frame.Open,
            frame.Close,
            frame.Dividends + frame.get(OPTIONAL, 0.0),
            strict=True,
        )
    ]
