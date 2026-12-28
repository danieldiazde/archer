"""The market gauge and the test of three more signs, on invented prices."""

import json
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest

from archer.analytics.dm import diebold_mariano
from archer.analytics.losses import qlike_loss
from archer.data.daily import completed_sessions
from archer.forecasts import daily, gauge
from archer.forecasts.arms import ARMS, log_har_vix

NOW = datetime(2026, 12, 28, 3, tzinfo=UTC)
START, END = date(2020, 1, 2), date(2026, 12, 24)
SESSIONS = tuple(d for d in completed_sessions(START, NOW) if d <= END)


def slow(rng, size, keep):
    """A series that wanders slowly around zero, with a spread of one."""
    found = np.empty(size)
    found[0] = rng.standard_normal()
    for i in range(1, size):
        step = np.sqrt(1 - keep**2) * rng.standard_normal()
        found[i] = keep * found[i - 1] + step
    return found


SPECIAL = 1200


def market(seed=0, help_from_signs=0.0):
    """Prices whose size of moves wanders. The VIX sees most of it, VVIX the rest.

    One special dividend of a tenth makes the plain prices fall without any loss.
    """
    rng = np.random.default_rng(seed)
    days = pd.DatetimeIndex(SESSIONS)
    n = len(days)
    seen, hidden = slow(rng, n, 0.98), slow(rng, n, 0.9)
    size = np.log(0.009) + 0.45 * seen + help_from_signs * hidden
    # Tomorrow's move follows from what the indexes showed tonight.
    scale = np.exp(np.r_[size[0], size[:-1]])
    night, day = (scale * rng.standard_normal(n) * w for w in (0.4, 0.9))
    whole = 100 * np.exp(np.cumsum(night + day))
    close = whole.copy()
    close[SPECIAL:] *= 0.9
    # On this scale the dividend is the share of the last close that was paid out.
    paid = np.zeros(n)
    paid[SPECIAL] = 0.1 * close[SPECIAL - 1]
    opened = close * np.exp(-day)
    wick = 1 + scale * np.abs(rng.standard_normal((2, n))) * 0.4
    spy = pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close) * wick[0],
            "Low": np.minimum(opened, close) / wick[1],
            "Close": close,
            "Adj Close": whole * 0.9,
            "Volume": 1e6,
            "Dividends": paid,
            "Stock Splits": 0.0,
        },
        index=days,
    )
    vix = 100 * np.sqrt(252) * np.exp(np.log(0.009) + 0.45 * seen)
    levels = {
        "^VIX": vix,
        "^VIX3M": vix * np.exp(-0.08 * slow(rng, n, 0.95)),
        "^VVIX": 90 * np.exp(0.15 * hidden),
        "^SKEW": 130 * np.exp(0.06 * slow(rng, n, 0.97)),
    }
    return {"SPY": spy} | {
        name: pd.DataFrame({"Close": x}, index=days) for name, x in levels.items()
    }


@pytest.fixture
def short(monkeypatch):
    """The rules of the plan for a shorter history, so that the tests stay quick."""
    for name, value in {
        "FIRST": START,
        "LAST": END,
        "WARMUP": 300,
        "LEAST_DAYS": 900,
        "LEAST_FALLS": 200,
        "NIGHTLY_FROM": pd.Timestamp("2022-01-03"),
    }.items():
        monkeypatch.setattr(gauge, name, value)


@pytest.fixture
def saved(short, monkeypatch, tmp_path):
    def save(frames, folder="study"):
        monkeypatch.setattr(gauge, "download", lambda names, sessions: frames)
        gauge.save_prices(tmp_path / folder, clock=lambda: NOW)
        return tmp_path / folder

    return save


def parts(root):
    history, levels = gauge._load(root)
    return history, levels, *gauge._designs(history, levels)


def test_the_old_model_answers_like_the_nightly_log(saved):
    history, _, days, old, _, usable = parts(saved(market()))
    assert usable.sum() == len(days) - 21
    for horizon in (1, 5, 21):
        target = gauge._targets(history.variance, horizon)
        found = gauge._walk(old, target, usable, horizon)
        for day in (400, 911, len(days) - 1):
            nightly = log_har_vix(history, days[day], horizon)
            assert found[day] == pytest.approx(nightly, rel=1e-9)


def test_no_forecast_or_chance_knows_a_later_day(saved):
    frames = market()
    one = parts(saved(frames))
    cut = 1100
    changed = {name: frame.copy() for name, frame in frames.items()}
    scaled = ["Open", "High", "Low", "Close", "Adj Close", "Dividends"]
    changed["SPY"].loc[changed["SPY"].index[cut + 1 :], scaled] *= 0.5
    for name in gauge.INDEXES:
        changed[name].iloc[cut + 1 :] *= 1.7
    two = parts(saved(changed, "changed"))
    # The first session has no move of its own, so the days start one later.
    last = cut - 1
    for column in (3, 4):
        for horizon in (1, 5, 21):
            pair = []
            for history, *rest in (one, two):
                target = gauge._targets(history.variance, horizon)
                f = gauge._walk(rest[column - 1], target, rest[4], horizon)
                deep = gauge._deepest(history.close, horizon).reindex(rest[1])
                pair.append((f, gauge._so_far(f, deep.to_numpy(), horizon)))
            (f1, s1), (f2, s2) = pair
            np.testing.assert_allclose(f1[: last + 1], f2[: last + 1], rtol=1e-12)
            pd.testing.assert_frame_equal(s1[: last + 1], s2[: last + 1])
            assert np.isfinite(f1[last]) and np.isfinite(s1.chance[last])
            assert not np.allclose(f1[last + 30 :], f2[last + 30 :])


def test_the_fixed_values_are_those_of_the_plan():
    """Whoever changes one has to change the plan, with a date and a reason."""
    assert (gauge.FIRST, gauge.LAST) == (date(2006, 1, 3), date(2026, 12, 24))
    assert (gauge.WARMUP, gauge.LEAST_DAYS, gauge.LEAST_FALLS) == (756, 2500, 252)
    assert (gauge.MOST_GAPS, gauge.LONGEST_REPEAT) == (0.05, 10)
    assert (gauge.MAIN, gauge.LEAST_GAIN, gauge.WORST) == (5, 0.02, 20)
    assert gauge.FALLS == {1: 0.02, 5: 0.04, 21: 0.08}
    assert (gauge.CALM, gauge.ROUGH) == (1 / 3, 4 / 5)
    assert gauge.NIGHTLY_FROM == pd.Timestamp(daily.START)


def test_the_page_would_say_the_same_as_the_record_on_the_last_evening(saved):
    """The saved falls and evenings, against the count that walks through the past."""
    root = saved(market(7))
    report = gauge.measure(root)
    history, _, days, old, _, usable = parts(root)
    forecasts, last = {}, {}
    for horizon in gauge.FALLS:
        target = gauge._targets(history.variance, horizon)
        found = gauge._walk(old, target, usable, horizon)
        deepest = gauge._deepest(history.close, horizon).reindex(days).to_numpy()
        said = gauge._so_far(found, deepest, horizon)
        forecasts[horizon], last[horizon] = found[-1], said.iloc[-1]
        # The record belongs to the old model, which the gauge reads.
        known = said.chance.notna() & np.isfinite(deepest)
        assert report["record"][str(horizon)]["said"] == pytest.approx(
            said.chance[known].mean()
        )
    assert len(set(forecasts.values())) == 3
    shown = gauge.reading(forecasts, report["gauge"])
    for row in shown["rows"]:
        there = last[row["sessions"]]
        assert row["chance"] == pytest.approx(there.chance, abs=0.002)
        assert row["usual"] == pytest.approx(there.usual)
    assert shown["rougher_than"] == pytest.approx(last[5].rougher_than, abs=0.002)
    assert shown["word"] == gauge.word(last[5].rougher_than)


def test_the_worst_days_are_losses_and_not_dividends(saved):
    frames = market(6)
    report = gauge.measure(saved(frames))
    whole = frames["SPY"]["Adj Close"].pct_change()
    listed = report["worst"]["days"]
    since = whole[whole.index >= report["worst"]["from"]]
    worst = since.nsmallest(gauge.WORST)
    assert [x["day"] for x in listed] == [f"{d:%Y-%m-%d}" for d in worst.index]
    assert [x["change"] for x in listed] == pytest.approx(worst.tolist())
    assert str(SESSIONS[SPECIAL]) not in [x["day"] for x in listed]
    plain = frames["SPY"]["Close"].pct_change()
    assert plain.idxmin() == pd.Timestamp(SESSIONS[SPECIAL])


def test_the_nightly_model_learns_only_from_its_own_years(saved):
    root = saved(market(8))
    history, _, days, old, _, usable = parts(root)
    target = gauge._targets(history.variance, 21)
    whole = gauge._walk(old, target, usable, 21)
    start = days.get_loc(gauge.NIGHTLY_FROM)
    short = gauge._walk(old[start:], target[start:], usable[start:], 21)
    ratio = short / whole[start:]
    level = whole[start:][np.isfinite(ratio)]
    ratio = ratio[np.isfinite(ratio)]
    found = gauge._nightly(old, target, usable, whole, 21, days)
    assert found["days"] == len(ratio)
    assert found["all"] == pytest.approx(np.median(ratio))
    rough = ratio[level >= np.quantile(level, 0.8)]
    assert found["rough"] == pytest.approx(np.median(rough))


def test_signs_that_help_pass_and_empty_ones_do_not(saved):
    report = gauge.measure(saved(market(help_from_signs=0.35)))
    assert report["verdict"] == "pass"
    assert report["main"]["gain"] > 0.05 and report["main"]["p"] < 0.01
    assert min(report["main"][k] for k in ("first_half", "second_half")) > 0
    empty = [
        gauge.measure(saved(market(seed), f"empty-{seed}")) for seed in range(1, 5)
    ]
    assert "pass" not in {r["verdict"] for r in empty}
    assert "fail" in {r["verdict"] for r in empty}


def test_the_report_is_complete_and_can_be_saved(saved):
    report = gauge.measure(saved(market(3)))
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    main = report["main"]
    # 21 days to warm up, 300 to learn and an outcome of 5 sessions on both ends.
    assert main["days"] == len(SESSIONS) - 1 - 21 - 300 - 5 + 1 - 5
    assert report["prices"]["missing"] == 0
    assert set(report["other_horizons"]) == {"1", "21"}
    vix = market(3)["^VIX"]["Close"].to_numpy()
    calm = [k for k in range(len(vix)) if vix[k] < np.median(vix[: k + 1])]
    first = SESSIONS.index(date.fromisoformat(main["from"]))
    known = [k for k in calm if first <= k < len(vix) - 5]
    assert report["calm_days"]["days"] == len(known)
    for found in report["nightly_against_study"].values():
        assert found["days"] > 300
        assert found["all"] == pytest.approx(1, abs=0.2)
        assert found["rough"] == pytest.approx(1, abs=0.3)
    past = report["gauge"]
    assert (past["from"], past["to"]) == (main["from"], main["to"])
    assert len(past["evenings"]) == main["days"] + 5
    assert past["evenings"] == sorted(past["evenings"])
    assert gauge.reading(dict.fromkeys((1, 5, 21), 1e-4), past)["word"]
    for horizon, fall in (("1", 0.02), ("5", 0.04), ("21", 0.08)):
        past = report["gauge"]["falls"][horizon]
        assert past["fall"] == fall and past["scaled"] == sorted(past["scaled"])
        record = report["record"][horizon]
        # A month has too few separate cases here for a close match.
        far = 0.1 if horizon == "21" else 0.03
        assert record["said"] == pytest.approx(record["came"], abs=far)
        assert record["fifths"][-1]["said"] > record["fifths"][0]["said"]
    # Rough days follow rough days here, so the gauge has to see that.
    assert report["record"]["1"]["fifths"][-1]["came"] > 0.05
    assert report["record"]["1"]["fifths"][0]["came"] < 0.02
    assert report["record"]["1"]["gain_over_usual"] > 0.02


def test_a_day_without_an_index_value_is_left_out_for_both(saved):
    frames = market()
    gone = [700, 701, 1500]
    frames["^SKEW"].iloc[gone[0]] = np.nan
    frames["^VIX3M"] = frames["^VIX3M"].drop(frames["^VIX3M"].index[gone[1]])
    frames["^VVIX"].iloc[gone[2]] = 0.0
    root = saved(frames)
    history, _, days, old, new, usable = parts(root)
    lost = {days.get_loc(pd.Timestamp(SESSIONS[k])) for k in gone}
    assert set(np.flatnonzero(~usable)[21:]) == lost
    target = gauge._targets(history.variance, 5)
    for design in (old, new):
        assert set(np.flatnonzero(np.isnan(gauge._walk(design, target, usable, 5)))) > (
            lost
        )
    found = gauge.coverage(root)
    assert found["missing"] == 3
    assert found["missing_by_index"] == {"^VIX": 0, "^VIX3M": 1, "^VVIX": 1, "^SKEW": 1}
    assert set(found["starts"].values()) == {str(SESSIONS[0])}


def test_an_index_that_starts_later_is_no_gap(saved):
    frames = market()
    frames["^VVIX"] = frames["^VVIX"].iloc[100:]
    found = gauge.coverage(saved(frames))
    assert found["missing"] == 0
    assert found["from"] == str(SESSIONS[100])
    assert found["sessions"] == len(SESSIONS) - 100
    assert found["starts"]["^VVIX"] == str(SESSIONS[100])


def test_a_row_on_a_holiday_does_not_stop_the_study(saved):
    whole = gauge.coverage(saved(market()))
    frames = market()
    holiday = pd.Timestamp("2024-07-04")
    assert holiday.date() not in SESSIONS
    for name, frame in frames.items():
        frame.loc[holiday] = 91.0 if name == "^VVIX" else np.nan
        frames[name] = frame.sort_index()
    assert gauge.coverage(saved(frames, "holiday")) == whole


def test_an_index_that_stands_still_stops_the_study(saved):
    frames = market()
    frames["^SKEW"].iloc[500:510] = 130.0
    found = gauge.coverage(saved(frames, "ten"))
    assert found["longest_repeat"]["^SKEW"] == 10
    frames["^SKEW"].iloc[510] = 130.0
    with pytest.raises(ValueError, match="repeats one value"):
        gauge.measure(saved(frames, "eleven"))


def test_too_little_data_stops_before_any_result(saved, monkeypatch):
    frames = market()
    frames["^SKEW"].iloc[200:300] = np.nan
    with pytest.raises(ValueError, match="without an index value"):
        gauge.measure(saved(frames, "gaps"))
    frames = market()
    frames["^SKEW"] = frames["^SKEW"].iloc[700:]
    with pytest.raises(ValueError, match="Too few days"):
        gauge.measure(saved(frames, "short"))
    frames = market()
    frames["^SKEW"].iloc[:] = np.nan
    with pytest.raises(ValueError, match=r"No values for \^SKEW"):
        gauge.coverage(saved(frames, "none"))


def test_prices_are_saved_once_and_whole(saved, monkeypatch):
    root = saved(market())
    before = (root / gauge.PRICES).read_bytes()
    assert saved(market(5)) == root
    assert (root / gauge.PRICES).read_bytes() == before
    assert [p.name for p in root.iterdir()] == [gauge.PRICES]


def test_prices_that_cannot_be_right_are_refused(saved, monkeypatch, tmp_path):
    frames = market()
    del frames["^VVIX"]
    with pytest.raises(ValueError, match=r"\^VVIX"):
        saved(frames)
    frames = market()
    frames["SPY"] = frames["SPY"].drop(frames["SPY"].index[50])
    with pytest.raises(ValueError, match="sessions"):
        saved(frames)
    with pytest.raises(ValueError, match="not over"):
        gauge.save_prices(
            tmp_path / "early", clock=lambda: datetime(2026, 12, 24, 12, tzinfo=UTC)
        )
    assert not list(tmp_path.rglob("*.gz"))


def test_the_deepest_fall_looks_at_every_close_until_the_end():
    close = pd.Series([100.0, 97, 99, 90, 95, 101, 102])
    one = np.expm1(gauge._deepest(close, 1))
    assert one[:3].round(4).tolist() == [-0.03, 0.0206, -0.0909]
    three = np.expm1(gauge._deepest(close, 3))
    assert three[0] == pytest.approx(-0.10)
    assert three[3] == pytest.approx(95 / 90 - 1)
    assert np.isnan(three[4:]).all() and np.isfinite(three[:4]).all()


def test_the_chance_so_far_agrees_with_a_slow_second_count(monkeypatch):
    monkeypatch.setattr(gauge, "LEAST_FALLS", 30)
    rng = np.random.default_rng(4)
    forecast = np.exp(rng.normal(-9, 1, 300))
    forecast[:10] = np.nan
    forecast[150] = np.nan
    for horizon, fall in gauge.FALLS.items():
        deepest = rng.normal(-0.02, 0.03, 300)
        deepest[-horizon:] = np.nan
        found = gauge._so_far(forecast, deepest, horizon)
        for day in range(300):
            past = [
                (deepest[s], deepest[s] / (horizon * forecast[s]) ** 0.5)
                for s in range(300)
                if s + horizon <= day and forecast[s] > 0
            ]
            if len(past) < 30 or not forecast[day] > 0:
                assert found.loc[day].isna().all()
                continue
            before = [f for f in forecast[:day] if f > 0]
            rougher = np.mean([f < forecast[day] for f in before])
            assert found.rougher_than[day] == pytest.approx(rougher)
            now = (horizon * forecast[day]) ** 0.5
            chance = np.mean([np.exp(z * now) <= 1 - fall for _, z in past])
            usual = np.mean([np.exp(x) <= 1 - fall for x, _ in past])
            assert found.chance[day] == pytest.approx(chance)
            assert found.usual[day] == pytest.approx(usual)


def test_the_record_compares_what_was_said_with_what_came():
    said = pd.DataFrame({"chance": [0.1, 0.2, 0.3, 0.4, 0.5, np.nan, 0.9]})
    said["usual"] = 0.4
    deepest = np.array([0, 0, -0.03, 0, -0.05, -0.09, np.nan])
    found = gauge._record(said, deepest, 1)
    assert found["days"] == 5
    assert found["said"] == pytest.approx(0.3) and found["came"] == pytest.approx(0.4)
    assert [x["came"] for x in found["fifths"]] == [0, 0, 1, 0, 1]
    assert [x["said"] for x in found["fifths"]] == [0.1, 0.2, 0.3, 0.4, 0.5]
    error = (0.1**2 + 0.2**2 + 0.7**2 + 0.4**2 + 0.5**2) / 5
    assert found["gain_over_usual"] == pytest.approx(1 - error / 0.24)
    assert gauge._record(said * np.nan, deepest, 1) == {"days": 0}


def test_the_worst_days_show_the_evening_before(monkeypatch):
    monkeypatch.setattr(gauge, "WORST", 2)
    days = pd.DatetimeIndex(SESSIONS[:7])
    close = pd.Series([100, 90, 89, 80, 81, 60, 61.0], index=days)
    chance = [np.nan, 0.01, 0.05, 0.02, 0.5, 0.6, 0.7]
    table = pd.DataFrame({"chance": chance, "usual": 0.1})
    table["rougher_than"] = [np.nan, 0.5, 0.1, 0.4, 0.95, 0.9, 0.8]
    found = gauge._worst(close, days, {1: table / 10, 5: table})
    # The fall of 10% on the second day has no evening with a gauge before it.
    assert [x["day"] for x in found["days"]] == [str(SESSIONS[5]), str(SESSIONS[3])]
    first, second = found["days"]
    assert first["change"] == pytest.approx(-21 / 81)
    assert first["word_before"] == "rough" and second["word_before"] == "calm"
    assert first["rougher_than"] == 0.95 and second["rougher_than"] == 0.1
    assert first["chance_before"] == pytest.approx(0.05)
    assert second["usual_before"] == pytest.approx(0.01)
    assert found["from"] == str(SESSIONS[2])
    # The last evening has no day after it.
    assert found["share_of_evenings"] == {"calm": 0.2, "normal": 0.4, "rough": 0.4}


@pytest.mark.parametrize(
    ("gain", "p", "first", "second", "said"),
    [
        (0.02, 0.049, 0.01, 0.03, "pass"),
        (0.0199, 0.001, 0.01, 0.03, "inconclusive"),
        (0.05, 0.05, 0.05, 0.05, "inconclusive"),
        (0.05, 0.01, -0.01, 0.11, "inconclusive"),
        (0.05, 0.01, 0.11, 0.0, "inconclusive"),
        (0.0, 0.01, 0.01, -0.01, "fail"),
        (-0.05, 0.001, -0.05, -0.05, "fail"),
    ],
)
def test_the_rule_of_the_plan(gain, p, first, second, said):
    main = {"gain": gain, "p": p, "first_half": first, "second_half": second}
    assert gauge.verdict(main) == said


def test_the_gain_is_the_fall_in_the_average_error():
    days = pd.DatetimeIndex(SESSIONS[:400])
    rng = np.random.default_rng(1)
    target = np.exp(rng.normal(-9, 0.5, 400))
    old, new = target * np.exp(rng.normal(0, 0.5, 400)), target.copy()
    new[200:] = old[200:]
    old[7], new[9], target[11] = np.nan, np.nan, np.nan
    found = gauge._compare(target, old, new, days, 5)
    assert found["days"] == 397
    assert found["first_half"] == pytest.approx(1, abs=0.01)
    assert found["second_half"] == pytest.approx(0, abs=0.05)
    assert 0.3 < found["gain"] < 0.7 and found["p"] < 0.001
    assert found["second_half_from"] == str(days[201].date())
    # Neighbouring weeks overlap, and the test has to know that.
    both = np.isfinite(target) & np.isfinite(old) & np.isfinite(new)
    real, before, after = (pd.Series(x[both]) for x in (target, old, new))
    losses = [qlike_loss(realized=real, forecast=f) for f in (after, before)]
    for horizon in (1, 5):
        tested = diebold_mariano(loss_a=losses[0], loss_b=losses[1], horizon=horizon)
        again = gauge._compare(target, old, new, days, horizon)
        assert again["p"] == pytest.approx(tested.p_value, rel=1e-9)
    assert gauge._compare(target, old * np.nan, new, days, 5) == {
        "days": 0,
        "gain": None,
    }


SCALED = [-3.0, -2.0, -1.0, 0.0, 1.0]
PAST = {
    "falls": {
        "1": {"fall": 0.02, "usual": 0.04, "scaled": SCALED},
        "5": {"fall": 0.04, "usual": 0.3, "scaled": SCALED},
        "21": {"fall": 0.08, "usual": 0.1, "scaled": SCALED},
    },
    "evenings": [0.5e-4, 0.8e-4, 1e-4, 4e-4],
}


def test_a_reading_scales_past_falls_to_tonight():
    found = gauge.reading({1: 0.01**2, 5: 0.01**2, 21: 0.02**2}, PAST)
    day, week, month = found["rows"]
    # A fall of 2% is 2.02 units of 1% here, and only one of five was as deep.
    assert day["chance"] == pytest.approx(0.2)
    assert week["chance"] == pytest.approx(0.4)
    assert month["chance"] == pytest.approx(0.6)
    assert [x["sessions"] for x in found["rows"]] == [1, 5, 21]
    assert [x["fall"] for x in found["rows"]] == [0.02, 0.04, 0.08]
    assert [x["usual"] for x in found["rows"]] == [0.04, 0.3, 0.1]
    # Between the lowest and the next one, a fifth of the way: 2.8 units.
    assert day["one_in_twenty"] == pytest.approx(1 - np.exp(-0.028))
    # The week decides how rough it is. Two of four evenings had a smaller forecast.
    assert found["rougher_than"] == 0.5 and found["word"] == "normal"
    with pytest.raises(ValueError, match="past evenings"):
        gauge.reading({1: 1e-4, 5: 1e-4, 21: 1e-4}, PAST | {"evenings": []})
    calm = gauge.reading({1: 1e-6, 5: 1e-6, 21: 1e-6}, PAST)
    assert calm["word"] == "calm" and calm["rows"][2]["chance"] == 0


@pytest.mark.parametrize("bad", [float("nan"), 0.0, -1e-4, float("inf")])
def test_no_reading_without_a_real_forecast(bad):
    with pytest.raises(ValueError, match="positive forecast"):
        gauge.reading({1: 1e-4, 5: bad, 21: 1e-4}, PAST)


def test_the_gauge_reads_an_arm_of_the_nightly_log():
    name, version = gauge.MODEL.split("@")
    assert ARMS["variance"][name, version] is log_har_vix


def test_the_words_change_where_the_page_says():
    assert gauge.word(0.33) == "calm"
    assert gauge.word(0.34) == gauge.word(0.79) == "normal"
    assert gauge.word(0.80) == "rough"
