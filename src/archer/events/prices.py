"""Find price changes that no holder earned, and list sudden ones for a person.

A reverse split that the provider missed looks like a huge gain. One such stock can
decide the average of a whole study, as an event or as a stock to compare with. The
list shows only prices. It says nothing about events, so reading it cannot tell
anyone which rule would help a study pass.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from .earnings import PAST, TIERS, frozen_sessions, usable

SUDDEN = 3.0
NEAR = 5


def broken(frame: pd.DataFrame) -> np.ndarray:
    """Mark sessions where the series no longer continues the same share.

    The price at least triples while trading does not rise. News that triples a price
    brings a rush of trading. A missed split or new shares after a bankruptcy do not.
    See docs/studies/crowd-jumps-revision.md for the cases behind this.
    """
    good = usable(frame)
    price, volume = frame["Adj Close"][good], frame["Volume"][good]
    # Compare with the last good session, also across blank days.
    odd = (price >= SUDDEN * price.shift(1)) & (volume <= volume.shift(1))
    return odd.reindex(frame.index, fill_value=False).to_numpy()


def sudden(name: str, frame: pd.DataFrame) -> list[dict]:
    """Every close that is three times, or a third of, the close before it."""
    good = frame[usable(frame)]
    price, volume = good["Adj Close"], good["Volume"]
    ratio = price / price.shift(1)
    usual = (good["Close"] * volume).rolling(PAST, min_periods=1).median().shift(1)
    floor = min(least for _, least, _ in TIERS)
    splits = frame.get("Stock Splits", pd.Series(0.0, index=frame.index)).fillna(0.0)
    odd = broken(good)
    found = []
    for at in np.flatnonzero((ratio >= SUDDEN) | (ratio <= 1 / SUDDEN)):
        day, before = good.index[at], good.index[at - 1]
        near = splits.loc[
            before - pd.Timedelta(days=NEAR) : day + pd.Timedelta(days=NEAR)
        ]
        after = price.iloc[min(at + NEAR, len(price) - 1)]
        found.append(
            {
                "ticker": name,
                "session": str(day.date()),
                "previous": str(before.date()),
                "times": float(f"{ratio.iloc[at]:.4g}"),
                "close": [
                    float(f"{x:.6g}") for x in good["Close"].iloc[at - 1 : at + 1]
                ],
                "volume": [float(x) for x in volume.iloc[at - 1 : at + 1]],
                "times_after_5": float(f"{after / price.iloc[at - 1]:.4g}"),
                "splits_nearby": {
                    str(d.date()): float(x) for d, x in near.items() if x
                },
                "usual_dollars": round(float(usual.iloc[at])),
                "in_a_group": bool(usual.iloc[at] >= floor),
                "broken": bool(odd[at]),
            }
        )
    return found


def check(root: Path) -> dict:
    """Report on the prices of one study, without touching them."""
    index = pd.DatetimeIndex(frozen_sessions(root))
    found, stocks = [], 0
    for path in sorted((root / "prices").glob("*.csv")):
        frame = pd.read_csv(path, index_col=0, parse_dates=True).reindex(index)
        found += sudden(path.stem, frame)
        stocks += 1
    return {"stocks": stocks, "sudden": found}
