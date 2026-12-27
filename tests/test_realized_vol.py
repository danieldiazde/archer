import numpy as np
import pandas as pd

from archer.features.realized_vol import _adjust_ohlc, daily_variance


def test_adjusted_bars_removes_split_jump() -> None:
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-02", "2020-01-03"]),
            "open": [100.0, 50.0],
            "high": [102.0, 51.0],
            "low": [98.0, 49.0],
            "close": [100.0, 50.0],
            "adj_close": [50.0, 50.0],
            "volume": [1000, 1000],
        }
    )

    adjusted = _adjust_ohlc(df)

    assert adjusted.loc[0, "open"] == 50.0
    assert adjusted.loc[0, "high"] == 51.0
    assert adjusted.loc[0, "low"] == 49.0
    assert adjusted.loc[0, "close"] == 50.0

    assert adjusted.loc[1, "open"] == 50.0
    assert adjusted.loc[1, "high"] == 51.0
    assert adjusted.loc[1, "low"] == 49.0
    assert adjusted.loc[1, "close"] == 50.0


def test_daily_variance_gk_total_adds_overnight_gap_to_intraday_gk() -> None:
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-02", "2020-01-03"]),
            "open": [100.0, 103.0],
            "high": [102.0, 106.0],
            "low": [99.0, 101.0],
            "close": [100.0, 104.0],
            "adj_close": [100.0, 104.0],
            "volume": [1000, 1000],
        }
    )

    out = daily_variance(df)

    overnight_1 = np.log(103.0 / 100.0)

    log_hl_1 = np.log(106.0 / 101.0)
    log_co_1 = np.log(104.0 / 103.0)

    intraday_gk_1 = 0.5 * log_hl_1**2 - (2.0 * np.log(2.0) - 1.0) * log_co_1**2

    expected_1 = overnight_1**2 + intraday_gk_1

    assert np.isnan(out.iloc[0])
    assert np.isclose(out.iloc[1], expected_1)


def simulate_intraday_gbm_ohlc(
    *,
    n_days: int,
    steps_per_day: int,
    sigma: float,
    seed: int,
    annual_log_drift: float = 0.0,
) -> pd.DataFrame:
    """
    Simulate OHLC bars from an intraday log-price process.
    """
    rng = np.random.default_rng(seed)

    dt = 1.0 / (252.0 * steps_per_day)
    log_price = np.log(100.0)

    rows: list[dict[str, object]] = []
    dates = pd.bdate_range("2010-01-04", periods=n_days)

    for current_date in dates:
        open_log = log_price

        shocks = rng.normal(
            loc=annual_log_drift * dt,
            scale=sigma * np.sqrt(dt),
            size=steps_per_day,
        )

        intraday_log_path = open_log + np.cumsum(shocks)

        full_log_path = np.r_[open_log, intraday_log_path]
        full_price_path = np.exp(full_log_path)

        open_price = full_price_path[0]
        high_price = full_price_path.max()
        low_price = full_price_path.min()
        close_price = full_price_path[-1]

        rows.append(
            {
                "date": current_date,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close_price,
                "adj_close": close_price,
                "volume": 1,
            }
        )

        log_price = full_log_path[-1]

    return pd.DataFrame(rows)


def test_recovers_known_volatility_without_overnight_gaps() -> None:
    df = simulate_intraday_gbm_ohlc(
        n_days=3_000, steps_per_day=390, sigma=0.20, seed=42
    )
    annual = np.sqrt(daily_variance(df).dropna().mean() * 252)
    assert abs(annual - 0.20) < 0.03
