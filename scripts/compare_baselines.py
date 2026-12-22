"""Compare volatility baselines on the S&P 500 history bundled with the arch package.

Prices run from 1999 to 2018, so this needs no market data provider for them. Supply
a CSV with DATE and CLOSE columns for the VIX, for example Cboe's daily history.
"""

import argparse
from functools import partial
from pathlib import Path

import arch.data.sp500
import numpy as np
import pandas as pd

from archer.analytics.dm import diebold_mariano
from archer.analytics.losses import loss_frame
from archer.analytics.walkforward import run_walkforward
from archer.features.implied_vol import vix_to_daily_variance
from archer.features.realized_vol import daily_variance
from archer.models.benchmarks import AlignedSeriesForecaster, NaiveMA22Forecaster
from archer.models.dataset import build_vol_dataset
from archer.models.fold import make_expanding_folds
from archer.models.har import HARForecaster
from archer.models.log_har import LogHARForecaster

PERIODS = (("2004", "2008"), ("2009", "2013"), ("2014", "2018"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vix", type=Path)
    parser.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 21])
    args = parser.parse_args()
    prices = arch.data.sp500.load().rename(columns=str.lower)
    # Match index levels, not total returns. The index pays no dividends itself.
    prices["adj_close"] = prices["close"]
    prices.index.name = "date"
    variance = daily_variance(prices.reset_index(), "gk_total").dropna()
    returns = np.log(prices["close"]).diff().dropna()
    levels = pd.read_csv(args.vix, parse_dates=["DATE"], index_col="DATE")["CLOSE"]
    days = variance.index.intersection(levels.index)
    variance, returns = variance.loc[days], returns.loc[days]
    implied = vix_to_daily_variance(
        levels.loc[days],
        calendar_horizon_days=30,
        trading_horizon_days=21,
        annual_calendar_days=365,
    )
    for horizon in args.horizons:
        ds = build_vol_dataset(variance=variance, returns=returns, horizon=horizon)
        panel = run_walkforward(
            ds=ds,
            folds=make_expanding_folds(ds, first_cutoff="2003-12-31"),
            model_factories=[
                NaiveMA22Forecaster,
                HARForecaster,
                partial(AlignedSeriesForecaster, name="vix_raw", series=implied),
                LogHARForecaster,
                partial(LogHARForecaster, implied=implied),
            ],
        )
        losses = loss_frame(panel, loss="qlike")
        rows = {}
        for name in losses:
            row = {"qlike": losses[name].mean()}
            row["vs_har_pct"] = 100 * (1 - row["qlike"] / losses["har"].mean())
            for start, end in PERIODS:
                part = losses.loc[start:end]
                row[f"{start}-{end}"] = 100 * (1 - part[name].mean() / part.har.mean())
            if name != "har":
                test = diebold_mariano(
                    loss_a=losses[name], loss_b=losses["har"], horizon=horizon
                )
                row["p_value"] = test.p_value
            rows[name] = row
        print(f"\nHorizon {horizon}, {len(losses)} forecasts, QLIKE")
        print(pd.DataFrame(rows).T.round(3).to_string())


if __name__ == "__main__":
    main()
