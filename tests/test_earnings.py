import json
from collections import Counter
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest

from archer.events import earnings
from archer.sessions import window

DAYS = window(date(2024, 12, 31), 1500)
INDEX = pd.DatetimeIndex(DAYS)
PRICES = earnings.PRICES


def prices(seed, spread=0.01, volume=1_000_000):
    rng = np.random.default_rng(seed)
    gap, move = rng.normal(0, spread / 2, len(DAYS)), rng.normal(0, spread, len(DAYS))
    close = 100 * np.exp((gap + move).cumsum())
    opened = close / np.exp(move)
    return pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close) * 1.001,
            "Low": np.minimum(opened, close) * 0.999,
            "Close": close,
            "Adj Close": close,
            "Volume": float(volume),
        },
        index=INDEX,
    )


def raise_from(frame, i, size):
    """Move every price from one open onwards."""
    frame.loc[INDEX[i] :, PRICES] *= np.exp(size)


def filing(ticker, i, clock="17:00:00"):
    return {"ticker": ticker, "accepted": f"{DAYS[i]}T{clock}.000Z", "items": ["2.02"]}


def one(frame, i=800, clock="17:00:00", dropped=None):
    frames = {"SPY": prices(1, 0.0005), "AAA": frame}
    rows = [filing("AAA", i, clock)]
    return earnings.events(
        rows, frames, DAYS, Counter() if dropped is None else dropped
    )


def test_reaction_and_return_never_share_a_session():
    plain = one(prices(2)).iloc[0]
    # Filed after the close of 800: the market reacts in 801 and Archer buys at 802.
    jumped = prices(2)
    raise_from(jumped, 801, 0.1)
    seen = one(jumped).iloc[0]
    assert seen["session"] == INDEX[801]
    assert seen["surprise"] > plain["surprise"] + 3
    assert seen["21"] == pytest.approx(plain["21"])
    # A gap into the open of 802 is lost. A move after it is earned.
    gap = prices(2)
    raise_from(gap, 802, 0.1)
    assert one(gap).iloc[0]["surprise"] == pytest.approx(plain["surprise"])
    assert one(gap).iloc[0]["21"] == pytest.approx(plain["21"])
    later = prices(2)
    raise_from(later, 803, 0.1)
    assert one(later).iloc[0]["21"] > plain["21"] + 0.08


@pytest.mark.parametrize(("clock", "seen"), [("12:00:00", 800), ("16:00:00", 801)])
def test_morning_release_is_traded_after_its_own_reaction(clock, seen):
    # 12:00 UTC is before the open of 800. 16:00 UTC is during that session.
    frame = prices(2)
    raise_from(frame, 800, 0.1)
    line = one(frame, clock=clock).iloc[0]
    assert line["session"] == INDEX[seen]
    assert line["surprise"] > 3
    assert abs(line["21"] - one(prices(2), clock=clock).iloc[0]["21"]) < 1e-9


def test_future_changes_no_input():
    frame = prices(2)
    before = one(frame).iloc[0]
    frame.loc[INDEX[802] :, PRICES] *= 0.2
    frame.loc[INDEX[802] :, "Volume"] = 1.0
    after = one(frame).iloc[0]
    known = ["ticker", "at", "session", "tier", "surprise"]
    assert after[known].equals(before[known])


def test_bad_data_is_dropped_and_counted():
    dropped = Counter()
    hole = prices(2)
    hole.loc[INDEX[790], "Volume"] = 0
    assert one(hole, dropped=dropped).empty
    assert one(prices(2, volume=1000), dropped=dropped).empty
    stops = prices(2)
    stops.loc[INDEX[810] :, PRICES] = np.nan
    line = one(stops, dropped=dropped).iloc[0]
    assert np.isfinite(line["5"]) and np.isnan(line["21"])
    assert dropped == {
        "incomplete history": 1,
        "too thinly traded": 1,
        "prices stop within 21 sessions": 1,
        "prices stop within 63 sessions": 1,
    }


@pytest.mark.parametrize(
    ("dollars", "expected"),
    [(6e7, "large"), (5e7, "large"), (2e7, "middle"), (3e6, "small"), (1e6, None)],
)
def test_tiers_follow_traded_dollars(dollars, expected):
    assert earnings.tier(dollars) == expected


def ranked(surprises, at=None):
    n = len(surprises)
    at = range(n) if at is None else at
    return pd.DataFrame({"at": at, "tier": "large", "surprise": surprises})


def test_ranking_uses_only_earlier_announcements():
    rng = np.random.default_rng(3)
    table = ranked(rng.normal(size=200))
    picks = earnings.choose(table)
    assert picks[:100].isna().all() and picks[100:].notna().all()
    changed = table.copy()
    changed.loc[151:, "surprise"] = 99.0
    assert earnings.choose(changed)[:151].equals(picks[:151])
    # Announcements from the same session are not known to each other.
    crowd = ranked([*([0.0] * 100), *([5.0] * 50)], [*range(100), *([100] * 50)])
    assert earnings.choose(crowd)[100:].all()


def test_costs_and_peers_set_the_edge():
    table = pd.DataFrame(
        {
            "session": INDEX[:4],
            "tier": ["large", "large", "small", "small"],
            "21": [0.05, 0.01, 0.03, 0.03],
        }
    )
    picks = pd.Series([True, False, True, False], dtype="boolean")
    edge = earnings.edges(table, picks, 21)
    assert edge["gross"].tolist() == pytest.approx([0.02, 0.0])
    assert edge["net"].tolist() == pytest.approx([0.019, -0.006])


def part(low, mean, high):
    return {"events": 100, "low_bp": low, "mean_bp": mean, "high_bp": high}


@pytest.mark.parametrize(
    ("whole", "early", "late", "expected"),
    [
        (part(1, 50, 99), 40, 60, "pass"),
        (part(-1, 50, 99), 40, 60, "inconclusive"),
        (part(1, 50, 99), -5, 90, "inconclusive"),
        (part(-60, -20, 24), -20, -20, "fail"),
        (part(-60, -20, 26), -20, -20, "inconclusive"),
    ],
)
def test_verdict_follows_the_registered_rule(whole, early, late, expected):
    halves = [part(0, m, 0) for m in (early, late)]
    assert earnings.verdict(whole, *halves) == expected
    assert earnings.verdict(whole, {"events": 3}, halves[1]) == "inconclusive"


@pytest.fixture
def study(tmp_path, monkeypatch):
    """Forty companies that report every quarter, some with a large good surprise."""
    monkeypatch.setattr(earnings, "START", DAYS[0])
    monkeypatch.setattr(earnings, "SPLIT", DAYS[850])
    rng = np.random.default_rng(4)
    names = [f"N{i:02d}" for i in range(40)]
    plan = {
        name: {
            i: rng.choice([0.0, 0.08], p=[0.8, 0.2]) for i in range(80 + k, 1400, 63)
        }
        for k, name in enumerate(names)
    }
    rows = [filing(n, i) for n, when in plan.items() for i in when]
    (tmp_path / "filings.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    calls = []

    def run(drift):
        def feed(symbols, sessions):
            calls.append(tuple(symbols))
            frames = {}
            for k, name in enumerate(symbols):
                frames[name] = prices(1000 + k, 0.0005 if name == "SPY" else 0.01)
                for i, jump in plan.get(name, {}).items():
                    raise_from(frames[name], i + 1, jump)
                    raise_from(frames[name], i + 5, drift if jump else 0.0)
            return frames

        monkeypatch.setattr(earnings, "download", feed)
        clock = datetime(2025, 1, 1, 12, tzinfo=UTC)
        saved = earnings.save_prices(tmp_path, clock=lambda: clock)
        return saved, earnings.measure(tmp_path)

    run.calls, run.root = calls, tmp_path
    return run


def test_study_finds_a_planted_drift(study):
    saved, report = study(0.04)
    assert saved == {"saved": 41, "missing": []}
    assert report["through"] == str(DAYS[-6])
    assert report["verdict"] == "pass"
    assert 200 < report["horizons"]["21"]["gross"]["mean_bp"] < 400
    count = len(study.calls)
    assert study(0.0)[1] == report, "Saved prices must not be downloaded again."
    assert len(study.calls) == count


def test_study_does_not_pass_without_a_drift(study):
    report = study(0.0)[1]
    assert report["verdict"] != "pass"
    assert abs(report["horizons"]["21"]["gross"]["mean_bp"]) < 100


def test_a_run_that_dies_while_saving_leaves_no_half_file(tmp_path, monkeypatch):
    (tmp_path / "filings.jsonl").write_text("")
    monkeypatch.setattr(
        earnings,
        "download",
        lambda names, sessions: {n: prices(1).loc[: str(sessions[-1])] for n in names},
    )
    whole = pd.DataFrame.to_csv

    def dies(frame, path):
        whole(frame.iloc[:10], path)
        raise KeyboardInterrupt

    def clock():
        return datetime(2025, 1, 1, 12, tzinfo=UTC)

    monkeypatch.setattr(pd.DataFrame, "to_csv", dies)
    with pytest.raises(KeyboardInterrupt):
        earnings.save_prices(tmp_path, clock=clock)
    monkeypatch.setattr(pd.DataFrame, "to_csv", whole)
    assert earnings.save_prices(tmp_path, clock=clock)["saved"] == 1
    saved = pd.read_csv(tmp_path / "prices" / "SPY.csv")
    assert len(saved) > 100 and not list((tmp_path / "prices").glob("*.part"))
