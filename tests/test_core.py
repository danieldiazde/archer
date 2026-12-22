import csv
import hashlib
import json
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
from archer.revisions import ReviewRequired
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
    with pytest.raises(ReviewRequired, match="Market revision"):
        core.forward(tmp_path, clock=lambda: at(3))
    assert core.forward(tmp_path, clock=lambda: at(2)) == first


def changed(row, column, amount, scale=1.0, symbol=0):
    """The same feed after the vendor edits one bar, or rescales a history."""

    def download(symbols, sessions):
        data = feed(symbols, sessions)
        frame = data[symbols[symbol]]
        prices = ["Open", "High", "Low", "Close", "Adj Close"]
        frame[prices] *= scale
        if column == "Dividends":
            # Yahoo lowers earlier adjusted closes when a distribution appears.
            i = len(frame) + row
            frame.iloc[i, frame.columns.get_loc("Dividends")] = amount
            factor = 1 - amount / frame.Close.iloc[i - 1]
            frame.iloc[:i, frame.columns.get_loc("Adj Close")] *= factor
        else:
            frame.iloc[row, frame.columns.get_indexer(prices)] += amount
        return data

    return download


@pytest.mark.parametrize(("amount", "logged"), [(1e-6, 0), (0.05, 2)])
def test_small_revision_continues_without_touching_the_past(
    tmp_path, monkeypatch, amount, logged
):
    monkeypatch.setattr(investable, "download", feed)
    clean = core.forward(tmp_path / "clean", clock=lambda: at(2))
    clean = core.forward(tmp_path / "clean", clock=lambda: at(3))
    first = core.forward(tmp_path / "paper", clock=lambda: at(2))
    monkeypatch.setattr(investable, "download", changed(-2, "Close", amount))
    second = core.forward(tmp_path / "paper", clock=lambda: at(3))
    assert [r["field"] for r in second["revisions"]] == ["open", "close"][:logged]
    assert second["accepted_revision"] is None
    if logged:
        change = second["revisions"][1]
        assert change["session"] == "2025-01-02"
        assert change["now"] - change["was"] == pytest.approx(amount)
        assert second["views"]["trend"] != clean["views"]["trend"]
    # The locked orders fill at the next open exactly as they would have.
    assert second["fills"] == clean["fills"]
    assert second["nav_usd"] == clean["nav_usd"]
    with sqlite3.connect(tmp_path / "paper" / "core.sqlite") as db:
        raw = db.execute("SELECT raw FROM closes ORDER BY session").fetchone()[0]
    assert json.loads(raw) == first


def test_large_revision_needs_the_exact_token(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    core.forward(tmp_path, clock=lambda: at(2))
    monkeypatch.setattr(investable, "download", changed(-2, "Close", 1))
    with pytest.raises(ReviewRequired) as stop:
        core.forward(tmp_path, clock=lambda: at(3))
    with pytest.raises(ReviewRequired):
        core.forward(tmp_path, clock=lambda: at(3), accept="000000000000")
    # Approval covers the numbers that were shown, not whatever arrives next.
    monkeypatch.setattr(investable, "download", changed(-2, "Close", 2))
    with pytest.raises(ReviewRequired):
        core.forward(tmp_path, clock=lambda: at(3), accept=stop.value.token)
    monkeypatch.setattr(investable, "download", changed(-2, "Close", 1))
    record = core.forward(tmp_path, clock=lambda: at(3), accept=stop.value.token)
    assert record["accepted_revision"] == stop.value.token
    assert len(record["revisions"]) == 2


def test_late_distribution_is_reviewed_then_paid_once(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    core.forward(tmp_path, clock=lambda: at(2))
    third = core.forward(tmp_path, clock=lambda: at(3))
    sixth = core.forward(tmp_path, clock=lambda: at(6))
    # The vendor first reports a 0.50 distribution for January 6 on January 7.
    monkeypatch.setattr(investable, "download", changed(-2, "Dividends", 0.5, symbol=1))
    with pytest.raises(ReviewRequired, match="dividend") as stop:
        core.forward(tmp_path, clock=lambda: at(7))
    record = core.forward(tmp_path, clock=lambda: at(7), accept=stop.value.token)
    # Shares held into January 6 come from the January 3 close.
    asset = record["revisions"][0]["asset"]
    holdings = third["books"]["buy_hold"]["holdings"]
    owed = 0.5 * next(h["shares"] for h in holdings if h["asset"] == asset)
    assert owed > 0
    assert record["late_distributions_usd"]["buy_hold"] == pytest.approx(owed)
    cash = [r["books"]["buy_hold"]["cash"] for r in (sixth, record)]
    assert cash[1] - cash[0] == pytest.approx(owed)
    # An unscheduled book ends where a timely report would have left it.
    timely = tmp_path / "timely"
    for day, row in ((2, None), (3, None), (6, -1), (7, -2)):
        source = changed(row, "Dividends", 0.5, symbol=1) if row else feed
        monkeypatch.setattr(investable, "download", source)
        paid = core.forward(timely, clock=lambda day=day: at(day))
    assert paid["revisions"] == []
    assert record["nav_usd"]["buy_hold"] == pytest.approx(paid["nav_usd"]["buy_hold"])
    # The next run already has the corrected bar and must not pay again.
    monkeypatch.setattr(investable, "download", changed(-3, "Dividends", 0.5, symbol=1))
    after = core.forward(tmp_path, clock=lambda: at(8))
    assert after["revisions"] == []
    assert after["books"]["buy_hold"]["cash"] == pytest.approx(cash[1])


def test_distribution_before_the_series_pays_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    core.forward(tmp_path, clock=lambda: at(2))
    monkeypatch.setattr(investable, "download", changed(-2, "Dividends", 0.5))
    with pytest.raises(ReviewRequired) as stop:
        core.forward(tmp_path, clock=lambda: at(3))
    record = core.forward(tmp_path, clock=lambda: at(3), accept=stop.value.token)
    assert set(record["late_distributions_usd"].values()) == {0.0}


def test_split_cannot_be_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    core.forward(tmp_path, clock=lambda: at(2))
    # Another edit in the same history must not disguise the split.
    monkeypatch.setattr(investable, "download", changed(-9, "Close", 3, scale=0.5))
    with pytest.raises(ValueError, match="rescaled") as stop:
        core.forward(tmp_path, clock=lambda: at(3))
    assert not isinstance(stop.value, ReviewRequired)


def test_record_written_before_revision_logging_can_continue(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    old = core.forward(tmp_path, clock=lambda: at(2))
    for key in (
        "revision_limit_bp",
        "revisions",
        "accepted_revision",
        "late_distributions_usd",
    ):
        del old[key]
    raw = json.dumps(old, sort_keys=True)
    with sqlite3.connect(tmp_path / "core.sqlite") as db:
        db.execute(
            "UPDATE closes SET raw=?, digest=?",
            (raw, hashlib.sha256(raw.encode()).hexdigest()),
        )
    assert core.forward(tmp_path, clock=lambda: at(3))["step"] == 1


def test_decision_at_the_opening_bell_is_too_late(tmp_path, monkeypatch):
    before, bell = at(2), datetime(2025, 1, 3, 14, 30, tzinfo=UTC)
    calls = []

    def download(symbols, sessions):
        calls.append(sessions)
        return feed(symbols, sessions)

    monkeypatch.setattr(investable, "download", download)
    with pytest.raises(ValueError, match="Next open has passed"):
        core.forward(tmp_path, clock=lambda: bell)
    assert calls == []
    # The download can also outlast the window.
    tick = iter((before, bell))
    with pytest.raises(ValueError, match="missed next open"):
        core.forward(tmp_path, clock=lambda: next(tick))
    assert len(calls) == 1
    assert core.forward(tmp_path, clock=lambda: before)["step"] == 0


def test_each_book_reviews_on_its_published_schedule():
    sessions = completed_sessions(at(2).date() - timedelta(days=400), at(2))[-253:]
    sessions += tuple(advance(at(2).date(), n) for n in range(1, 24))
    market = feed(("A", "B", "C", "D", "E", "F"), sessions)
    bars = [b for symbol, frame in market.items() for b in to_bars(symbol, frame)]
    panel = _panel(bars, False)
    reviewed = {key: [] for key in core._BOOKS}
    state = None
    for i in range(252, len(sessions)):
        state = core._mark(
            [bar for row in panel[i - 252 : i + 1] for bar in row], state, sessions[i]
        )
        for key, order in state["orders"].items():
            if "weights" in order:
                reviewed[key].append(state["step"])
    # Intervals from docs/core.md, written out rather than read from the runner.
    assert reviewed == {
        "buy_hold": [0],
        "equal": [0, 21],
        "trend": [0, 21],
        "trend_5": [0, 5, 10, 15, 20],
        "trend_1": list(range(24)),
    }


@pytest.mark.parametrize(
    ("percent", "held"), [(0.05, False), (0.099, False), (0.101, True), (0.15, True)]
)
def test_price_review_starts_at_a_tenth_of_a_percent(
    tmp_path, monkeypatch, percent, held
):
    monkeypatch.setattr(investable, "download", feed)
    first = core.forward(tmp_path, clock=lambda: at(2))
    close = first["panel"][-1][-1]["close"]
    assert first["panel"][-1][-1]["asset"] == "SPY"
    monkeypatch.setattr(
        investable, "download", changed(-2, "Close", close * percent / 100)
    )
    if held:
        with pytest.raises(ReviewRequired):
            core.forward(tmp_path, clock=lambda: at(3))
    else:
        assert len(core.forward(tmp_path, clock=lambda: at(3))["revisions"]) == 2


def test_even_a_tiny_distribution_change_needs_review(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    core.forward(tmp_path, clock=lambda: at(2))
    # About 0.02% of the price, well inside the limit for ordinary prices.
    monkeypatch.setattr(investable, "download", changed(-2, "Dividends", 0.02))
    with pytest.raises(ReviewRequired, match="dividend"):
        core.forward(tmp_path, clock=lambda: at(3))


def test_late_distribution_uses_shares_held_before_a_rebalance(tmp_path, monkeypatch):
    monkeypatch.setattr(investable, "download", feed)
    core.forward(tmp_path, clock=lambda: at(2))
    third = core.forward(tmp_path, clock=lambda: at(3))
    sixth = core.forward(tmp_path, clock=lambda: at(6))
    late = changed(-2, "Dividends", 0.5, symbol=1)
    monkeypatch.setattr(investable, "download", late)
    with pytest.raises(ReviewRequired) as stop:
        core.forward(tmp_path, clock=lambda: at(7))
    record = core.forward(tmp_path, clock=lambda: at(7), accept=stop.value.token)
    asset = record["revisions"][0]["asset"]

    def shares(state):
        holdings = state["books"]["trend_1"]["holdings"]
        return next(h["shares"] for h in holdings if h["asset"] == asset)

    # The daily book traded on January 6, so the two dates give different answers.
    assert shares(third) != pytest.approx(shares(sixth), rel=1e-6)
    assert record["late_distributions_usd"]["trend_1"] == pytest.approx(
        0.5 * shares(third), rel=1e-9
    )


def test_withdrawn_distribution_cannot_overdraw_a_book():
    sessions = completed_sessions(at(2).date() - timedelta(days=400), at(2))[-253:]
    sessions += tuple(advance(at(2).date(), n) for n in range(1, 4))
    symbols = ("A", "B", "C", "D", "E", "F")
    paid, withdrawn = feed(symbols, sessions), feed(symbols, sessions)
    for symbol in symbols:
        for market in (paid, withdrawn):
            # Every asset rises, so the daily book is fully invested.
            for column in ("Open", "Close"):
                market[symbol][column] = [100 + 0.1 * i for i in range(len(sessions))]
    paid["A"].iloc[-2, 6] = 5.0

    def rows(market):
        return _panel(
            [b for s, frame in market.items() for b in to_bars(s, frame)], False
        )

    state, states = None, {}
    for i in range(252, 255):
        bars = [bar for row in rows(paid)[i - 252 : i + 1] for bar in row]
        state = core._mark(bars, state, sessions[i])
        states[sessions[i]] = state
    assert state["books"]["trend_1"]["cash"] == pytest.approx(0, abs=1e-6)
    bars = [bar for row in rows(withdrawn)[3:256] for bar in row]
    with pytest.raises(ReviewRequired) as stop:
        core._mark(bars, state, sessions[255])
    with pytest.raises(ValueError, match="trend_1 cannot repay"):
        core._mark(
            bars,
            state,
            sessions[255],
            accept=stop.value.token,
            books_before=lambda day: states[sessions[sessions.index(day) - 1]]["books"],
        )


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
    with sqlite3.connect(tmp_path / "experiments.sqlite") as db:
        raw = db.execute("SELECT raw FROM panels").fetchone()[0]
    sessions = {row["session"] for row in csv.DictReader(raw.decode().splitlines())}
    assert (min(sessions), max(sessions)) == ("2015-01-02", "2025-12-31")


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
