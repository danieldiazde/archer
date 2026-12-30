import json
from collections import Counter
from datetime import date

import numpy as np
import pandas as pd
import pytest
from trading_days import window

from archer.events import bench, crowd, earnings
from archer.events.bench import Plan, judge, lucky_chance, neutral, smallest_visible

LARGE, MIDDLE, SMALL = 1e8, 2e7, 5e6


def names(count):
    return np.array([f"S{i:03d}" for i in range(count)])


def make(returns, dollars=LARGE):
    """The dict that crowd.panels returns, built directly from 21-session returns."""
    returns = np.atleast_2d(np.asarray(returns, dtype=float))
    dollars = np.broadcast_to(np.asarray(dollars, dtype=float), returns.shape).copy()
    data = {
        "names": names(returns.shape[1]),
        "dollars": dollars,
        "return_21": returns,
    }
    return data, pd.bdate_range("2018-01-01", periods=len(returns))


def signals(events, scores=None):
    """events is a list of (row, column)."""
    table = pd.DataFrame(
        [(f"S{column:03d}", at) for at, column in events], columns=["ticker", "at"]
    )
    return table if scores is None else table.assign(score=scores)


def one_day(returns, scores=None, dollars=LARGE, events=None, **plan):
    data, index = make([returns], dollars)
    if events is None:
        events = range(len(returns) if scores is None else len(scores))
    table = signals([(0, c) for c in events], scores)
    kind = plan.pop("kind", "buy" if scores is None else "ranking")
    return judge(table, data, index, Plan(kind, **plan), draws=200)


# Ties and costs, worked by hand.

# Ten events among 30 stocks. A fifth of ten is two places on each side.
SCORES = [1, 1, 1, 2, 2, 2, 2, 3, 3, 3]


def tied(top, dollars=LARGE, **plan):
    returns = np.zeros(30)
    returns[3:7] = 0.5
    returns[7:10] = [0.0, top, 2 * top]
    return one_day(returns, SCORES, dollars, **plan)


def test_tied_scores_share_the_places():
    report = tied(0.029)
    total = 4 * 0.5 + 3 * 0.029
    # A value is the return minus the mean of the 29 others: (30 r - total) / 29.
    # Three events share two places, so each of them has weight 2/3.
    best = (30 * 0.029 - total) / 29
    worst = (30 * 0.0 - total) / 29
    assert report["favorites_bp"] == round(1e4 * best - 10, 1)
    assert report["least_liked_bp"] == round(1e4 * worst, 1)
    # The gross spread is 30/29 * 2.9% = 3%. Both sides cost 10 bp.
    assert report["main_bp"] == 280.0
    assert report["events"] == 10


def test_a_gross_spread_below_the_cost_of_both_sides_is_a_loss():
    report = tied(0.0029, SMALL)
    assert report["main_bp"] == 30.0 - 120.0


def test_what_a_signal_knows_is_asked_before_costs():
    free, paid = tied(0.0029, SMALL, charged=False), tied(0.0029, SMALL)
    # The gap is 30/29 * 0.29% = 30 bp, and both sides cost 60 bp.
    assert free["main_bp"] == 30.0 and paid["main_bp"] == -90.0
    assert free["favorites_bp"] - paid["favorites_bp"] == 60.0
    assert free["least_liked_bp"] == paid["least_liked_bp"]
    assert free["luck"] < paid["luck"]
    assert free["before_costs"] and "before_costs" not in paid
    returns = np.zeros(11)
    returns[0] = 0.05
    assert one_day(returns, events=[0], charged=False)["main_bp"] == 500.0


def test_weights_of_a_cell():
    data, index = make(np.zeros((1, 30)))
    table = bench._measure(
        signals([(0, c) for c in range(15)], [1] * 5 + [2] * 5 + [3] * 5),
        data,
        index,
        Plan("ranking"),
        Counter(),
    )
    ranked = bench._rank(table, index, Plan("ranking"), Counter())
    # Three of 15 places. The five best events share them.
    np.testing.assert_allclose(ranked["favorite"], [0] * 10 + [0.6] * 5)
    np.testing.assert_allclose(ranked["least"], [0.6] * 5 + [0] * 10)


def test_equal_scores_make_no_difference():
    returns = np.linspace(-0.2, 0.2, 30)
    report = one_day(returns, [7.0] * 20)
    assert report["main_bp"] == -20.0
    assert report["luck"] == 1.0
    assert report["median_bp"] is None


def test_buy_pays_the_cost_and_avoid_does_not():
    returns = np.zeros(11)
    returns[0] = 0.05
    buy = one_day(returns, dollars=MIDDLE, events=[0])
    assert buy["main_bp"] == 500.0 - 25
    avoid = one_day(returns, dollars=MIDDLE, events=[0], kind="avoid")
    assert avoid["main_bp"] == -500.0
    assert avoid["median_bp"] == 500.0
    assert buy["std_bp"] is None


def test_a_replacement_is_another_stock_of_the_same_group():
    # The event is the best of its group of 11. The other group did far better.
    returns = np.r_[0.1, np.zeros(10), np.full(11, 9.0)]
    dollars = np.r_[[LARGE] * 11, [SMALL] * 11]
    report = one_day(returns, dollars=dollars, events=[0])
    assert report["luck"] == round(1 / 201, 4)
    worst = one_day(-returns, dollars=dollars, events=[0], kind="avoid")
    assert worst["luck"] == round(1 / 201, 4)
    assert one_day(-returns, dollars=dollars, events=[0])["luck"] == 1.0


def test_chance_must_beat_what_is_left_after_costs():
    # The four best and the four worst are where they belong, but costs take more.
    returns = np.zeros(40)
    returns[16:20], returns[:4] = 0.0009, -0.0009
    report = one_day(returns, list(range(20)))
    assert report["main_bp"] == -1.5 and report["luck"] > 0.3
    returns = np.zeros(40)
    returns[:5] = 0.0009
    report = one_day(returns, events=range(5))
    assert report["main_bp"] == -1.9 and report["luck"] == 1.0
    assert one_day(-returns, events=range(5), kind="avoid")["luck"] < 0.05


def test_median_of_a_ranking_is_the_plain_median_of_the_favorites():
    returns = np.zeros(30)
    returns[[18, 19]] = 0.029, 0.058
    report = one_day(returns, list(range(20)))
    # Four favorites: rows 16 to 19, with returns 0, 0, 2.9% and 5.8%.
    assert report["median_bp"] == round(1e4 * (30 * 0.0145 - 0.087) / 29, 1)


def test_order_needs_five_events_and_two_scores():
    returns = np.arange(30) / 1000
    assert one_day(returns, list(range(20)))["order"] == 1.0
    assert one_day(returns, list(range(20))[::-1])["order"] == -1.0
    assert one_day(returns, [1.0] * 20)["order"] is None
    data, index = make(np.tile(returns, (25, 1)))

    def order(per_week):
        events = [(at, c) for at in (0, 5, 10) for c in range(per_week)]
        table = signals(events, [c for _, c in events])
        plan = Plan("ranking", stretch=1)
        return judge(table, data, index, plan, draws=50)["order"]

    assert order(5) == 1.0
    assert order(4) is None


# Counting and refusing.


def test_events_that_cannot_be_measured_are_counted():
    returns = np.zeros(23)
    returns[1] = np.nan
    dollars = np.full(23, LARGE)
    dollars[2] = 1e6
    dollars[13:] = SMALL
    # Group large: stocks 0, 3 to 12, so 10 others. Group small: 10 stocks, 9 others.
    table = signals([(0, 0), (0, 1), (0, 2), (0, 13)])
    table.loc[len(table)] = ["GONE", 0]
    data, index = make([returns], dollars)
    report = judge(table, data, index, Plan("buy"), draws=50)
    assert report["events"] == 1
    assert report["dropped"] == {
        "no prices": 1,
        "no trading group": 1,
        "no complete 21-session return": 1,
        "too few other stocks": 1,
    }


def test_a_small_cell_is_left_out():
    returns = np.zeros(30)
    assert one_day(returns, list(range(10)))["events"] == 10
    report = one_day(returns, list(range(9)))
    assert report["events"] == 0
    assert report["dropped"] == {"fewer than 10 events in its group and period": 9}
    assert report["main_bp"] is None and report["luck"] is None
    assert report["verdict"] == "too few events"
    json.dumps(report, allow_nan=False)


def test_no_signals_at_all():
    data, index = make(np.zeros((3, 12)))
    report = judge(signals([]), data, index, Plan("buy"), draws=10)
    assert report["events"] == 0 and report["verdict"] == "too few events"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"horizon": 10}, "horizon"),
        ({"horizon": 63}, "horizon"),
        ({"part": 0.0}, "part"),
        ({"part": 0.51}, "part"),
        ({"stretch": 0}, "stretch"),
        ({"luck": 0.0}, "luck"),
        ({"luck": 0.05}, "luck"),
        ({"kind": "short"}, "kind"),
    ],
)
def test_bad_plans_are_refused(change, message):
    data, index = make(np.zeros((3, 12)))
    plan = Plan(**{"kind": "ranking"} | change)
    with pytest.raises(ValueError, match=message):
        judge(signals([(0, 0)], [1.0]), data, index, plan)


def test_half_is_an_allowed_part():
    assert one_day(np.zeros(30), list(range(10)), part=0.5)["events"] == 10


@pytest.mark.parametrize(
    ("table", "message"),
    [
        (signals([(0, 0), (0, 0)], [1.0, 2.0]), "Duplicate"),
        (signals([(0, 0)], [np.nan]), "finite"),
        (signals([(0, 0)], [np.inf]), "finite"),
        (signals([(0, 0)]), "columns"),
        (signals([(3, 0)], [1.0]), "outside"),
        (signals([(-1, 0)], [1.0]), "outside"),
        (signals([(0.5, 0)], [1.0]), "whole"),
    ],
)
def test_bad_signals_are_refused(table, message):
    data, index = make(np.zeros((3, 12)))
    with pytest.raises(ValueError, match=message):
        judge(table, data, index, Plan("ranking"))


# The same numbers as the studies, and no use of anything else.


def test_values_are_what_judge_averages():
    data, index = make([[0.1, 0.02, -0.04, 0.05] + [0.0] * 26])
    table, plan = signals([(0, 2), (0, 0)]), Plan("buy")
    found = bench.values(table, data, index, plan)
    assert list(found.columns) == ["ticker", "at", "value"]
    assert found["ticker"].tolist() == [data["names"][0], data["names"][2]]
    report = bench.judge(table, data, index, plan, draws=1)
    mean = found["value"].mean()
    cost = dict((n, bp) for n, _, bp in bench.TIERS)["large"] / 1e4
    assert report["main_bp"] == pytest.approx(1e4 * (mean - cost), abs=0.06)


def test_values_match_the_crowd_study():
    rng = np.random.default_rng(3)
    returns = rng.normal(0, 0.1, (40, 45))
    returns[rng.random(returns.shape) < 0.15] = np.nan
    dollars = rng.choice([LARGE, MIDDLE, SMALL, 1e6], 45, p=[0.45, 0.3, 0.2, 0.05])
    data, index = make(returns, dollars)
    events = [(at, c) for at in range(40) for c in range(0, 45, 3)]
    ours_dropped, theirs_dropped = Counter(), Counter()
    ours = bench._measure(
        signals(events), data, index, Plan("buy", horizon=21), ours_dropped
    )
    tiers = crowd.groups(data["dollars"])
    table = pd.DataFrame(
        [(c, at, index[at], tiers[at, c]) for at, c in events if tiers[at, c] >= 0],
        columns=["column", "at", "session", "tier"],
    )
    theirs = crowd.edges(data, table, 21, theirs_dropped)
    np.testing.assert_allclose(np.sort(ours["value"]), np.sort(theirs), atol=1e-12)
    for reason, lost in theirs_dropped.items():
        assert ours_dropped[reason] == lost


def test_only_the_group_and_the_holding_period_matter():
    days = pd.DatetimeIndex(window(date(2024, 12, 31), 220))

    def frame(seed):
        rng = np.random.default_rng(seed)
        close = 100 * np.exp(rng.normal(0, 0.02, len(days)).cumsum())
        return pd.DataFrame(
            {
                "Open": close,
                "High": close * 1.01,
                "Low": close * 0.99,
                "Close": close,
                "Adj Close": close,
                "Volume": 1e6,
            },
            index=days,
        )

    at = 120
    events = signals([(at, c) for c in range(10)], list(range(10)))

    def run(change):
        frames = {n: frame(i) for i, n in enumerate(names(25))}
        frames["SPY"] = frame(99)
        for one in frames.values():
            change(one)
        data = crowd.panels(frames, days)
        return judge(events, data, days, Plan("ranking"), draws=50)

    def later(one):
        one.loc[days[at + 22] :, earnings.PRICES] *= 1.7
        one.loc[days[at + 22] :, "Volume"] = 5.0

    def earlier(one):
        one.loc[days[: at - 1], "Adj Close"] *= 1.1
        one.loc[days[: at + 1], "High"] *= 1.05

    def held(one):
        one.loc[days[at + 21], ["Adj Close", "Close", "High"]] *= 1.3

    plain = run(lambda one: None)
    assert plain["events"] == 10
    assert run(later) == plain
    assert run(earlier) == plain
    assert run(lambda one: held(one) if one["Close"].iloc[0] < 100 else None) != plain


# The verdict.


@pytest.mark.parametrize(
    ("low", "high", "luck", "expected"),
    [
        (0.0001, 0.01, 0.025, "pass"),
        (0.0001, 0.01, 0.0251, "inconclusive"),
        (0.0, 0.01, 0.001, "inconclusive"),
        (0.0001, 0.002, 0.5, "fail"),
        (-0.01, 0.00249, 0.001, "fail"),
        # Sure, and still too small to be worth having.
        (0.0001, 0.00249, 0.001, "fail"),
        (-0.01, 0.0025, 0.001, "inconclusive"),
    ],
)
def test_verdict(monkeypatch, low, high, luck, expected):
    monkeypatch.setattr(bench, "_estimate", lambda *a: (0.0, low, high))
    monkeypatch.setattr(bench, "_replaced", lambda *a: luck)
    data, index = make(np.zeros((40, 12)))
    table = signals([(at, c) for at in range(40) for c in range(3)])
    report = judge(table, data, index, Plan("buy", stretch=1), draws=10)
    assert report["verdict"] == expected


@pytest.mark.parametrize(("luck", "expected"), [(0.01, "pass"), (0.02, "inconclusive")])
def test_several_signs_can_share_the_limit(monkeypatch, luck, expected):
    monkeypatch.setattr(bench, "_estimate", lambda *a: (0.0, 0.0001, 0.01))
    monkeypatch.setattr(bench, "_replaced", lambda *a: luck)
    data, index = make(np.zeros((40, 12)))
    table = signals([(at, c) for at in range(40) for c in range(3)])
    plan = Plan("buy", stretch=1, luck=0.0125)
    assert judge(table, data, index, plan, draws=10)["verdict"] == expected


def test_a_stricter_limit_widens_the_range():
    data, index, events, _ = world(3)
    ranges = [
        judge(signals(events), data, index, Plan("buy", stretch=1, luck=x), draws=2000)
        for x in (0.025, 0.0025)
    ]
    usual, strict = ranges
    assert strict["low_bp"] < usual["low_bp"] < usual["high_bp"] < strict["high_bp"]
    assert strict["main_bp"] == usual["main_bp"]


def test_enough_events_and_enough_stretches():
    data, index = make(np.full((60, 40), 0.0))
    data["return_21"][:, :13] = 0.1

    def run(weeks, per_week, extra=(), **plan):
        events = [(5 * w, c) for w in range(weeks) for c in range(per_week)]
        plan = Plan("buy", **{"stretch": 1} | plan)
        return judge(signals(events + list(extra)), data, index, plan, draws=100)

    assert run(8, 13)["verdict"] == "pass"
    assert run(7, 13)["verdict"] == "too few events"
    assert run(10, 10)["verdict"] == "pass"
    assert run(9, 11)["events"] == 99
    assert run(9, 11)["verdict"] == "too few events"
    assert run(9, 11, least=99)["verdict"] == "pass"


def test_a_stretch_spans_two_holding_periods():
    data, index = make(np.zeros((300, 12)))
    events = signals([(at, 0) for at in range(0, 300, 5)])
    report = judge(events, data, index, Plan("buy"), draws=10)
    # 60 weeks of 5 sessions. Two holdings of 21 sessions are 8.4, so 9 weeks.
    assert (report["blocks"], report["stretches"]) == (60, 7)
    assert report["range_covers"] == "companies and time"
    assert report["verdict"] == "too few events"
    for stretch, stretches, covers in [
        (1, 60, "companies"),
        (8, 8, "companies"),
        (9, 7, "companies and time"),
    ]:
        plan = Plan("buy", stretch=stretch)
        report = judge(events, data, index, plan, draws=10)
        assert (report["stretches"], report["range_covers"]) == (stretches, covers)


def test_a_stretch_of_days_counts_the_weekends():
    data, index = make(np.zeros((300, 12)))
    events = signals([(at, 0) for at in range(300)])
    report = judge(events, data, index, Plan("buy", block="D"), draws=10)
    # 300 sessions span 418 days. Two holdings of 21 sessions are 58.5 of them.
    assert (index[-1] - index[0]).days + 1 == 418
    assert report["stretches"] == 8


def test_groups_get_a_range_only_with_enough_events():
    data, index = make(np.zeros((40, 24)), [LARGE] * 12 + [SMALL] * 12)
    events = [(at, c) for at in range(40) for c in range(3)]
    events += [(at, 12) for at in range(40)]
    report = judge(signals(events), data, index, Plan("buy", stretch=1), draws=10)
    assert report["by_group"]["large"] == {
        "events": 120,
        "main_bp": -10.0,
        "low_bp": -10.0,
        "high_bp": -10.0,
    }
    assert report["by_group"]["small"] == {"events": 40, "main_bp": -60.0}
    assert report["by_group"]["middle"] == {"events": 0, "main_bp": None}
    json.dumps(report, allow_nan=False)


def test_small_numbers_by_hand():
    buy, ranking = Plan("buy"), Plan("ranking")
    assert smallest_visible(400, 1000, buy) == pytest.approx(140)
    # A fifth of 1,000 is 200 on each side.
    assert smallest_visible(1000, 1000, ranking) == pytest.approx(280)
    assert lucky_chance(1) == pytest.approx(0.025)
    assert lucky_chance(2) == pytest.approx(1 - 0.975**2)
    assert lucky_chance(3, 0.5) == 0.875
    with pytest.raises(ValueError):
        smallest_visible(0, 1000, buy)


# Is the judge fair? Invented worlds.


def world(seed, edge=0.0):
    """150 stocks in three groups, 60 weekly sessions, fat tails, a shared shock per
    group and week, and a wider spread for smaller stocks."""
    rng = np.random.default_rng(seed)
    group = np.arange(150) % 3
    spread = np.array([0.07, 0.10, 0.14])[group]
    at = np.arange(0, 300, 5)
    returns = np.zeros((300, 150))
    noise = rng.standard_t(4, (60, 150)) / np.sqrt(2)
    returns[at] = noise * spread + rng.normal(0, 0.03, (60, 3))[:, group]
    events = [(a, c) for a in at for c in rng.choice(150, 12, replace=False)]
    scores = rng.normal(size=len(events))
    rows, columns = np.array(events).T
    returns[rows, columns] += edge
    data, index = make(returns, np.array([LARGE, MIDDLE, SMALL])[group])
    return data, index, events, scores


def ranked_edge(seed, edge):
    data, index, events, scores = world(seed)
    rows, columns = np.array(events).T
    data["return_21"][rows, columns] += np.where(scores > 0.84, edge, 0.0)
    plan = Plan("ranking", stretch=1)
    return judge(signals(events, scores), data, index, plan, draws=200)


@pytest.mark.parametrize("kind", ["ranking", "buy", "avoid"])
def test_a_worthless_idea_rarely_passes(kind, monkeypatch):
    # Without costs, so that only the statistics keep it from passing.
    monkeypatch.setattr(bench, "TIERS", tuple((n, f, 0.0) for n, f, _ in bench.TIERS))
    passed = 0
    for seed in range(200):
        data, index, events, scores = world(seed)
        table = signals(events, scores if kind == "ranking" else None)
        report = judge(table, data, index, Plan(kind, stretch=1), draws=200)
        passed += report["verdict"] == "pass"
    assert passed <= 10


@pytest.mark.parametrize("kind", ["ranking", "buy", "avoid"])
def test_a_large_edge_passes(kind):
    passed = 0
    for seed in range(30):
        edge = 2 * smallest_visible(720, 1100, Plan(kind)) / 1e4
        if kind == "ranking":
            report = ranked_edge(seed, edge)
        else:
            sign = 1 if kind == "buy" else -1
            data, index, events, _ = world(seed, sign * edge)
            plan = Plan(kind, stretch=1)
            report = judge(signals(events), data, index, plan, draws=200)
        passed += report["verdict"] == "pass"
    assert passed >= 28


def test_scores_that_only_follow_good_weeks_do_not_pass():
    data, index, events, noise = world(5)
    rows, columns = np.array(events).T
    good = np.random.default_rng(1).normal(0, 0.05, 300)[rows]
    # In a good week every event beats its group, and every score is high.
    data["return_21"][rows, columns] += good
    table = signals(events, good * 100 + noise / 100)
    report = judge(table, data, index, Plan("ranking", stretch=1), draws=400)
    assert report["low_bp"] > 0
    assert report["luck"] > 0.2
    assert report["verdict"] != "pass"


def test_weights_move_only_within_a_group_and_a_week():
    returns = np.zeros((10, 40))
    dollars = [LARGE] * 20 + [SMALL] * 20
    events = []
    for week, at in enumerate((0, 5)):
        for group, first in enumerate((0, 20)):
            good = week == group
            returns[at, first : first + 5] = 0.1 if good else -0.1
            events += [(at, c, float(good)) for c in range(first, first + 5)]
    data, index = make(returns, dollars)
    table = signals([(a, c) for a, c, _ in events], [s for *_, s in events])
    report = judge(table, data, index, Plan("ranking"), draws=200)
    assert report["main_bp"] > 1000
    assert report["luck"] == 1.0


def test_repeated_signals_need_long_stretches(monkeypatch):
    """The same stocks every week, held 21 sessions, so that holdings overlap."""
    monkeypatch.setattr(bench, "TIERS", tuple((n, f, 0.0) for n, f, _ in bench.TIERS))
    passed = Counter()
    for seed in range(60):
        rng = np.random.default_rng(seed)
        path = (rng.standard_t(4, (541, 60)) * 0.017).cumsum(axis=0)
        data, index = make(path[21:] - path[:-21])
        chosen = rng.choice(60, 20, replace=False)
        table = signals([(at, c) for at in range(0, 520, 5) for c in chosen])
        for stretch in (1, None):
            plan = Plan("buy", stretch=stretch)
            report = judge(table, data, index, plan, draws=200)
            passed[stretch] += report["low_bp"] > 0
    assert passed[None] <= 5 < passed[1]


def test_draws_in_pieces_and_row_order_change_nothing(monkeypatch):
    data, index, events, scores = world(2)
    table = signals(events, scores)
    for kind in ("ranking", "buy"):
        whole = judge(table, data, index, Plan(kind), draws=100)
        with monkeypatch.context() as patch:
            patch.setattr(bench, "CHUNK", 2000)
            assert judge(table, data, index, Plan(kind), draws=100) == whole
        mixed = table.sample(frac=1, random_state=4)
        assert judge(mixed, data, index, Plan(kind), draws=100) == whole


# A hidden swing that no measure explains.


def season(seed, events, swing):
    """One earnings season: each company once in 12 weeks and a score that says
    nothing. Each month the favorites and the least liked drift apart at random."""
    rng = np.random.default_rng(seed)
    group = np.arange(events) % 3
    week = rng.integers(0, 12, events)
    returns = np.zeros((60, events))
    returns[::5] = rng.standard_t(4, (12, events)) / np.sqrt(2) * 0.11
    scores = rng.random(events)
    side = np.where(scores > 0.8, 0.5, np.where(scores < 0.2, -0.5, 0.0))
    month = rng.normal(0, swing, 3)[week // 4]
    returns[5 * week, np.arange(events)] += side * month
    data, index = make(returns, np.array([LARGE, MIDDLE, SMALL])[group])
    table = signals(list(zip(5 * week, range(events), strict=True)), scores)
    return judge(table, data, index, Plan("ranking", stretch=1), draws=200)


def test_a_hidden_swing_fools_one_period_more_than_two():
    def rate(swing):
        return [season(i, 5000, swing)["verdict"] == "pass" for i in range(60)]

    calm, swung = rate(0.0), rate(0.02)
    both = [a and b for a, b in zip(swung[::2], swung[1::2], strict=True)]
    assert np.mean(calm) <= 0.05
    assert np.mean(swung) >= 0.08
    assert np.mean(both) < np.mean(swung) / 2


# Returns beyond similar stocks.


def market(stocks=240, sessions=420, seed=0):
    rng = np.random.default_rng(seed)
    days = pd.DatetimeIndex(window(date(2024, 12, 31), sessions))
    frames = {}
    for i, name in enumerate([*names(stocks), "SPY"]):
        spread = 0.008 + 0.03 * rng.random() if name != "SPY" else 0.001
        close = 100 * np.exp(rng.normal(0, spread, sessions).cumsum())
        frames[name] = pd.DataFrame(
            {
                "Open": close,
                "High": close * 1.001,
                "Low": close * 0.999,
                "Close": close,
                "Adj Close": close,
                "Volume": np.full(sessions, [1e6, 3e5, 1e5][i % 3]) * rng.random(),
            },
            index=days,
        )
        frames[name]["Volume"] += 1e5
    return frames, days


def quick(frames, days):
    """The parts of crowd.panels that neutral reads, for prices without gaps."""
    stocks = sorted(frames.keys() - {"SPY"})
    table = {
        key: pd.DataFrame({n: frames[n][key] for n in stocks})
        for key in ("Open", "Close", "Volume")
    }
    traded = table["Close"] * table["Volume"]
    gain = table["Close"].shift(-21) / table["Open"].shift(-1) - 1
    return {
        "names": np.array(stocks),
        "dollars": traded.rolling(63).median().shift(1).to_numpy(copy=True),
        "return_21": gain.to_numpy(),
    }


@pytest.fixture(scope="module")
def panel():
    frames, days = market()
    return quick(frames, days), frames, days


def test_measures_by_hand_and_from_the_past_only(panel):
    data, frames, days = panel
    measures = bench._measures(data, frames, days)
    price = np.log(frames["S000"]["Adj Close"].to_numpy())
    at = 300
    expected = [
        price[at - 21] - price[at - 252],
        price[at] - price[at - 21],
        np.diff(price[at - 63 : at + 1]).std(ddof=1),
        data["dollars"][at, 0],
    ]
    np.testing.assert_allclose(measures[at, 0], expected)
    assert np.isnan(measures[251, 0, 0]) and np.isfinite(measures[252, 0, 0])

    changed = {name: frame.copy() for name, frame in frames.items()}
    for frame in changed.values():
        frame.loc[days[at + 1] :, earnings.PRICES] *= 2.0
        frame.loc[days[at + 1] :, "Volume"] *= 7.0
    after = bench._measures(quick(changed, days), changed, days)
    np.testing.assert_array_equal(after[: at + 1], measures[: at + 1])


def test_a_return_across_a_broken_price_is_unknown(panel):
    data, frames, days = panel
    changed = dict(frames)
    changed["S000"] = frames["S000"].copy()
    changed["S000"].loc[days[200] :, earnings.PRICES] *= 250
    changed["S000"].loc[days[200] :, "Volume"] *= 0.5
    measures = bench._measures(data, changed, days)[:, 0]
    # Both ends of the year are clean, but the break lies between them.
    assert np.isnan(measures[300, 0]) and np.isfinite(measures[300, 1])
    assert np.isnan(measures[210, 1]) and np.isnan(measures[210, 2])
    assert np.isfinite(measures[222, 1])


def test_places_run_from_the_lowest_to_the_highest():
    measures = np.array([[[3.0], [1.0], [np.nan], [2.0], [99.0]]])
    members = np.array([[True, True, True, True, False]])
    places = bench._places(measures, members)[0, :, 0]
    np.testing.assert_allclose(places, [0.5, -0.5, 0.0, 0.0, 0.0])


def test_residuals_agree_with_least_squares(panel, monkeypatch):
    data, frames, days = panel
    sectors = {n: "ABC"[i % 3] for i, n in enumerate(data["names"])}
    sectors |= {n: "TINY" for n in data["names"][:9]}
    del sectors[data["names"][9]]
    left = neutral(data, frames, days, sectors)["return_21"]
    at = 300
    tier = crowd.groups(data["dollars"])[at]
    target = data["return_21"][at]
    known = np.flatnonzero((tier >= 0) & np.isfinite(target))
    assert len(known) == 240
    places = bench._places(
        bench._measures(data, frames, days), crowd.groups(data["dollars"]) >= 0
    )[at]
    labels = [sectors.get(n, "rest") for n in data["names"]]
    labels = ["rest" if x == "TINY" else x for x in labels]
    design = np.column_stack(
        [tier == g for g in range(3)]
        + [[x == name for x in labels] for name in ("A", "B", "C", "rest")]
        + [places]
    ).astype(float)[known]
    fitted = np.linalg.lstsq(design, target[known])[0]
    np.testing.assert_allclose(
        left[at, known], target[known] - design @ fitted, atol=1e-12
    )
    # The residuals add up to zero and are unrelated to each measure and constant.
    np.testing.assert_allclose(design.T @ left[at, known], 0, atol=1e-10)


@pytest.mark.parametrize("alone, known", [(1, False), (9, False), (10, True)])
def test_a_few_stocks_without_an_industry_get_no_result(
    panel, monkeypatch, alone, known
):
    data, frames, days = panel
    measures = bench._measures(data, frames, days)
    monkeypatch.setattr(bench, "_measures", lambda *a: measures)
    sectors = {n: "ABC"[i % 3] for i, n in enumerate(data["names"])}
    for name in data["names"][:alone]:
        del sectors[name]
    one = data | {"return_21": np.full_like(data["return_21"], np.nan)}
    one["return_21"][300] = data["return_21"][300]
    left = neutral(one, frames, days, sectors)["return_21"][300]
    assert np.isfinite(left[:alone]).all() == known
    assert np.isfinite(left[alone:]).all()


def test_a_day_needs_enough_stocks(monkeypatch):
    frames, days = market(stocks=200, sessions=100)
    data = quick(frames, days)
    # One group, and every stock trades a different amount.
    data["dollars"][:] = LARGE + np.arange(200)

    # The measures do not change between calls, and computing them takes a while.
    measures = bench._measures(data, frames, days)
    monkeypatch.setattr(bench, "_measures", lambda *a: measures)

    def known(stocks):
        part = data | {"return_21": data["return_21"].copy()}
        part["return_21"][:, stocks:] = np.nan
        return int(np.isfinite(neutral(part, frames, days)["return_21"][70]).sum())

    assert known(200) == 200
    assert known(199) == 0
    monkeypatch.setattr(bench, "STOCKS_LEAST", 0)
    # One group and three known measures are four fitted numbers. The past year is
    # not known yet, so it is not fitted.
    assert known(40) == 40
    assert known(39) == 0


def test_a_style_that_a_score_picks_up_does_not_pass_when_neutral(panel, monkeypatch):
    data, frames, days = panel
    measures = bench._measures(data, frames, days)
    monkeypatch.setattr(bench, "_measures", lambda *a: measures)
    volatility = bench._places(measures, crowd.groups(data["dollars"]) >= 0)[:, :, 2]
    secret = np.random.default_rng(9).random(240) - 0.5
    events = [(at, c) for at in range(260, 395, 5) for c in range(240)]
    rows, columns = np.array(events).T
    plan = Plan("ranking", stretch=1)

    def run(score, edge, fair):
        returns = data["return_21"] + 0.05 * (volatility > 0) + edge * (secret > 0.3)
        styled = data | {"return_21": returns}
        if fair:
            styled = neutral(styled, frames, days)
        table = signals(events, score[rows, columns])
        return judge(table, styled, days, plan, draws=200)

    assert run(volatility, 0.0, fair=False)["verdict"] == "pass"
    assert run(volatility, 0.0, fair=True)["verdict"] != "pass"
    both = volatility + np.broadcast_to(secret, volatility.shape)
    assert run(both, 0.05, fair=True)["verdict"] == "pass"
