"""Produce a self-contained synthetic example using the real journal and intake paths."""

from datetime import UTC, date, datetime, timedelta
from math import sin
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from archer.allocation import InverseVolatility, TopTwo
from archer.baskets import BasketPlan, compare_baskets
from archer.data.daily import completed_sessions
from archer.investable import Universe
from archer.ledger import Bar
from archer.operations.__main__ import render
from archer.operations.monitor import inspect, refresh

NAMES = ("ALFA", "BETA", "GAMA", "IOTA", "KAPA", "ZETA")
END = datetime(2026, 12, 19, 2, tzinfo=UTC)


def demo(folder: Path, output: Path) -> None:
    days = completed_sessions(date(2025, 5, 1), END)
    bars = []
    for j, name in enumerate(NAMES):
        for i, day in enumerate(days):
            op = (
                50
                + j * 12
                + (0.025 + 0.004 * j) * i
                + (6 + j) * sin(0.052 * i + j)
                + 1.5 * sin(0.46 * i + 2 * j)
            )
            bars.append(
                Bar(
                    asset=name,
                    session=day,
                    open=op,
                    close=op + 0.8 * sin(0.7 * i + 3 * j),
                )
            )
    basket = folder / "basket"
    compare_baskets(
        bars,
        basket,
        first_fill=days[-85],
        capital=1000,
        candidates={
            "top_two": BasketPlan(TopTwo(), 5),
            "inverse_vol": BasketPlan(InverseVolatility(), 5),
        },
    )
    spec = Universe(
        version="synthetic", assets={k: k for k in NAMES}, profiles={"demo": NAMES}
    )

    def fake(req):
        d = days[-2] if str(days[-2]) in req.full_url else days[-1]
        tickers = NAMES if d == days[-2] else NAMES[:-1]
        return {
            "bars": {
                v.asset: [
                    dict(
                        t=f"{d}T05:00:00Z",
                        o=v.open,
                        h=max(v.open, v.close) + 1,
                        l=min(v.open, v.close) - 1,
                        c=v.close,
                        v=25000,
                    )
                ]
                for v in bars
                if v.session == d and v.asset in tickers
            }
        }

    with patch.dict(
        "os.environ", APCA_API_KEY_ID="fixture", APCA_API_SECRET_KEY="fixture"
    ):
        for stamp in (END - timedelta(days=1), END):
            refresh(folder, "alpaca", spec, get=fake, clock=lambda stamp=stamp: stamp)
    render(output, inspect(folder, "alpaca", spec, END), basket, demo=True)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        demo(Path(temp), Path("runs/Archer-Inspector.html"))
