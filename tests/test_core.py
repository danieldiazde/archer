import sqlite3
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from archer import core, investable
from archer.allocation import EqualWeight, TrendToCash
from archer.baskets import _panel, compare_baskets
from archer.data.daily import completed_sessions, to_bars
from archer.experiments import history
from archer.portfolio import AssetView, PortfolioSnapshot
from archer.sessions import advance


def view(*returns):
    return PortfolioSnapshot(
        snapshot_id="v",
        as_of=date(2025, 1, 2),
        assets=tuple(
            AssetView(asset=k, current_weight_bp=0, return_252=r)
            for k, r in zip("ABC", returns, strict=True)
        ),
    )


def test_filter_preserves_original_slots_even_with_rounding():
    s = view(0.1, 0.2, 0.3)
    assert TrendToCash().decide(s) == EqualWeight().decide(s)
    assert [w.bp for w in TrendToCash().decide(view(0.01, 0, -0.02)).weights] == [
        3334,
        0,
        0,
    ]
    assert [w.bp for w in TrendToCash().decide(view(0, -0.1, -0.5)).weights] == [
        0,
        0,
        0,
    ]
    with pytest.raises(ValueError, match="252"):
        TrendToCash().decide(view(None, 0.01, 0.1))


def feed(symbols, sessions):
    data = {}
    for i, s in enumerate(symbols):
        index = pd.DatetimeIndex(sessions)
        px = pd.Series(
            [
                100 + (d - date(2024, 1, 1)).days * (0.01 if i % 2 else -0.01)
                for d in sessions
            ],
            index=index,
        )
        data[s] = pd.DataFrame(
            {
                "Open": px,
                "Close": px,
                "Adj Close": px,
                "High": px,
                "Low": px,
                "Volume": 1000000,
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            }
        )
    return data


def at(day):
    return datetime(2025, 1, day, 22, tzinfo=UTC)


def test_forward_lock_fill_once_no_backdating(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)

    def step(day):
        return core.forward(tmp_path, clock=lambda: at(day))

    first = step(2)
    assert first["session"] == "2025-01-02"
    assert first["next_open"] == "2025-01-03"
    assert first["fills"] == {}
    assert all(b["cash"] == 1000 for b in first["books"].values())
    assert len(first["orders"]["trend"]["weights"]) == 6
    assert sum(w["bp"] for w in first["orders"]["trend"]["weights"]) == 5000
    assert step(2) == first
    next_day = step(3)
    assert next_day["next_open"] == "2025-01-06"
    assert all(
        o["kind"] == "abstain"
        for key, o in next_day["orders"].items()
        if key != "trend_1"
    )
    assert "weights" in next_day["orders"]["trend_1"]
    assert all(f["fee"] > 0 for f in next_day["fills"].values())
    assert step(3) == next_day
    with pytest.raises(ValueError, match="consecutive"):
        step(7)
    assert step(6)["fills"]["trend"]["fee"] == 0


def test_no_retroactive_signal_or_revised_price(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    tick = iter((at(2), at(3)))
    with pytest.raises(ValueError, match="open"):
        core.forward(tmp_path, clock=lambda: next(tick))
    first = core.forward(tmp_path, clock=lambda: at(2))
    assert first["fills"] == {}

    def revised(symbols, sessions):
        prices = feed(symbols, sessions)
        prices[symbols[0]].iloc[-2, 0:5] += 1
        return prices

    monkeypatch.setattr(investable, "download", revised)
    with pytest.raises(ValueError, match="revision"):
        core.forward(tmp_path, clock=lambda: at(3))


def test_study_registers_same_panel_before_run(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    keys = core.register_study(tmp_path, datetime(2026, 1, 6, 22, tzinfo=UTC))
    trials = history(tmp_path)
    assert (
        [t["experiment"] for t in trials]
        == keys
        == ["core_trend_21", "core_trend_5", "core_trend_1"]
    )
    assert {t["state"] for t in trials} == {"registered"}
    assert len({t["panel_sha256"] for t in trials}) == 1
    assert [t["plan"]["candidate"]["interval"] for t in trials] == [21, 5, 1]
    assert all(t["plan"]["last_mark"] == "2025-12-31" for t in trials)


def test_forward_matches_historical_ledger_over_two_rebalances(tmp_path):

    sessions = completed_sessions(at(2).date() - timedelta(days=400), at(2))[-253:]

    sessions += tuple(advance(at(2).date(), n) for n in range(1, 24))
    market = feed(("A", "B", "C", "D", "E", "F"), sessions)
    # Introduce a distribution and an overnight gap.
    market["A"].iloc[-4, 6] = 0.7
    market["B"].iloc[-1, 0] *= 1.03
    bars = [b for symbol, frame in market.items() for b in to_bars(symbol, frame)]
    panel = _panel(bars, False)
    state = None
    for i in range(252, len(sessions)):
        state = core._mark(
            [bar for row in panel[i - 252 : i + 1] for bar in row], state, sessions[i]
        )
        if i == 273:
            assert "weights" in state["orders"]["trend"]
            assert state["orders"]["buy_hold"]["kind"] == "abstain"
    report = compare_baskets(
        bars,
        tmp_path / "run",
        capital=1000,
        cost_bp=10,
        first_fill=sessions[253],
        candidates={k: v for k, v in core._BOOKS.items() if k.startswith("trend")},
    )
    for key, nav in state["nav_usd"].items():
        assert nav == pytest.approx(report[key]["ending_wealth"])


def test_changed_rules_or_damaged_paper_book_block_next_fill(tmp_path, monkeypatch):

    monkeypatch.setattr(investable, "download", feed)
    core.forward(tmp_path, clock=lambda: at(2))
    with monkeypatch.context() as m:
        m.setattr(core, "_COST_BP", 20)
        with pytest.raises(ValueError, match="Changed"):
            core.forward(tmp_path, clock=lambda: at(3))
    with sqlite3.connect(tmp_path / "core.sqlite") as db:
        db.execute("UPDATE closes SET raw='{}'")
    with pytest.raises(ValueError, match="Damaged"):
        core.forward(tmp_path, clock=lambda: at(2))
