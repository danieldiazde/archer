"""Where invented forecasts were wrong."""

import math
from datetime import UTC, date, datetime

import numpy as np
import pytest

from archer.forecasts.log import Forecast, Outcome, Question, Recorded
from archer.forecasts.stocks import ARM
from archer.ideas import misses
from archer.sessions import advance

FIRST = date(2025, 3, 3)
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def question(asset="SPY", at=0, horizon=1, target="variance"):
    day = advance(FIRST, at)
    return Question(asset=asset, target=target, horizon=horizon, as_of=day)


def forecast(q, value, arm="har", features=None):
    known = {} if value is not None else {"reason": "none"}
    body = Forecast(
        question=q,
        arm=arm,
        version="1",
        status="ok" if value is not None else "abstain",
        value=value,
        features=features or {},
        code_sha256="x",
        **known,
    )
    return Recorded[Forecast](at=NOW, body=body)


def outcome(q, value):
    return Recorded[Outcome](at=NOW, body=Outcome(question=q, value=value))


def series(errors, horizon=1, asset="SPY", arm="har", forecast_value=1e-4):
    """One day per error, which is actual / forecast - 1."""
    asked = [question(asset, i, horizon) for i in range(len(errors))]
    return (
        [forecast(q, forecast_value, arm) for q in asked],
        [
            outcome(q, forecast_value * (1 + x))
            for q, x in zip(asked, errors, strict=True)
        ],
    )


def arm_row(result, horizon=1):
    return next(r for r in result["arms"] if r["horizon"] == horizon)


def test_loss_and_bias_average_the_assets_of_a_day_first():
    a, b, c = question("SPY", 0), question("GLD", 0), question("SPY", 1)
    forecasts = [forecast(q, 1e-4) for q in (a, b, c)]
    outcomes = [outcome(a, 2e-4), outcome(b, 1e-4), outcome(c, 4e-4)]
    result = misses.risk(forecasts, outcomes)
    # Day 1: losses 1 - ln 2 and 0, ratios 2 and 1. Day 2: loss 3 - ln 4, ratio 4.
    row = arm_row(result)
    assert row["arm"] == "har@1" and row["days"] == 2
    assert row["qlike"] == round(((1 - math.log(2)) / 2 + 3 - math.log(4)) / 2, 4)
    assert row["bias"] == 1.75  # (1.5 + 4) / 2 - 1
    spy = next(r for r in result["assets"] if r["asset"] == "SPY")
    assert spy["days"] == 2 and spy["bias"] == 2.0
    assert result["flagged"] == [] and result["looked_at"] == 0
    assert result["note"].startswith("It is too early")


def test_a_flat_day_is_clipped():
    q = question()
    result = misses.risk([forecast(q, 1e-4)], [outcome(q, 0.0)])
    # The clip is for QLIKE only. The bias takes the zero as it is.
    assert arm_row(result)["bias"] == -1.0
    assert arm_row(result)["qlike"] == round(1e-4 - math.log(1e-4) - 1, 4)
    assert result["worst"][0]["actual_vol_pct"] == 0.0


def test_twenty_days_can_flag_and_nineteen_cannot():
    errors = [0.4, 0.6] * 10
    result = misses.risk(*series(errors))
    assert arm_row(result)["flagged"] and result["looked_at"] == 2
    assert result["by_luck"] == 0.1
    assert [(r.get("asset"), r["bias"]) for r in result["flagged"]] == [
        (None, 0.5),
        ("SPY", 0.5),
    ]
    assert not result["note"].startswith("It is too early")
    assert misses.risk(*series(errors[:19]))["flagged"] == []
    assert misses.risk(*series(errors[:19]))["looked_at"] == 0


@pytest.mark.parametrize(("errors", "flagged"), [(1.95, False), (2.05, True)])
@pytest.mark.parametrize("sign", [1, -1])
def test_the_bias_must_pass_two_standard_errors(errors, flagged, sign):
    # Ten days at +s and ten at -s: standard deviation s * sqrt(20 / 19).
    s = 0.3
    error = s * math.sqrt(20 / 19) / math.sqrt(20)
    moves = [sign * errors * error + d for d in [s, -s] * 10]
    assert arm_row(misses.risk(*series(moves)))["flagged"] is flagged


def test_a_right_forecast_of_a_noisy_variance_is_not_flagged():
    # One day's variance around a right forecast: chi-square, 1 degree of freedom.
    draws = np.random.default_rng(7).chisquare(1, 400)
    right = misses.risk(*series(list(draws - 1)))
    assert arm_row(right)["days"] == 400 and not arm_row(right)["flagged"]
    low = arm_row(misses.risk(*series(list(1.5 * draws - 1))))
    assert low["flagged"] and low["bias"] > 0


def test_a_forecast_that_only_wobbles_is_not_called_too_low():
    # Half and one and a half times the truth, in turn. The sums agree.
    asked = [question(at=i) for i in range(40)]
    guesses = [forecast(q, (0.5 + i % 2) * 1e-4) for i, q in enumerate(asked)]
    row = arm_row(misses.risk(guesses, [outcome(q, 1e-4) for q in asked]))
    assert row["bias"] == 0.0 and not row["flagged"]


def test_one_wild_day_does_not_hide_a_steady_bias():
    # Every day is 10% above its forecast, so no error is left after the bias.
    asked = [question(at=i) for i in range(20)]
    levels = [100e-4] + [1e-4] * 19
    guesses = [forecast(q, x) for q, x in zip(asked, levels, strict=True)]
    truth = [outcome(q, 1.1 * x) for q, x in zip(asked, levels, strict=True)]
    row = arm_row(misses.risk(guesses, truth))
    assert row["bias"] == 0.1 and row["flagged"]


def test_the_assets_of_a_day_are_averaged_and_not_ranked():
    asked = [question(name) for name in ("SPY", "GLD", "TLT")]
    results = [outcome(q, x * 1e-4) for q, x in zip(asked, (1, 1, 7), strict=True)]
    assert arm_row(misses.risk([forecast(q, 1e-4) for q in asked], results))[
        "bias"
    ] == (2.0)


def test_overlapping_days_are_thinned_for_the_error():
    # Every fifth day alternates between 0 and 1, so the error uses those alone.
    logs = [(i // 5) % 2 if i % 5 == 0 else 0.5 for i in range(50)]
    row = arm_row(misses.risk(*series(logs, horizon=5)), 5)
    # Bias 0.5. Thinned error: sqrt(2.5 / 9) / sqrt(10) = 0.167, so 3 errors.
    assert row["bias"] == 0.5 and row["flagged"]
    wide = [1.6 * x - 0.65 for x in logs]
    # Bias 0.15 against a thinned error of 0.27. All days together would say 0.05.
    row = arm_row(misses.risk(*series(wide, horizon=5)), 5)
    assert row["bias"] == 0.15 and not row["flagged"]


def test_ten_separate_days_are_needed():
    logs = [0.5, 0.6] * 23
    assert arm_row(misses.risk(*series(logs, horizon=5)), 5)["flagged"]
    result = misses.risk(*series(logs[:45], horizon=5))
    assert not arm_row(result, 5)["flagged"] and result["looked_at"] == 0
    assert not result["note"].startswith("It is too early")


def test_worst_misses_come_from_the_arm_with_the_most_answers():
    logs = [0.1, 2.0, 0.2, -3.0, 1.0, 0.3, 1.5]
    forecasts, outcomes = series([math.exp(x) - 1 for x in logs])
    other, _ = series([9.0], arm="naive")
    unsettled = forecast(question(at=30), 1e-4, "naive")
    abstained = forecast(question(at=31), None, "naive")
    returns = question(target="return")
    result = misses.risk(
        [*forecasts, *other, unsettled, abstained, forecast(returns, 0.1)],
        [*outcomes, outcome(returns, 0.2)],
    )
    worst = result["worst"]
    # Losses by hand: 4.39 (2.0), 2.05 (-3.0), 1.98 (1.5), 0.72 (1.0), 0.05 (0.3).
    assert [w["as_of"] for w in worst] == [
        str(advance(FIRST, i)) for i in (1, 3, 6, 4, 5)
    ]
    assert {w["arm"] for w in worst} == {"har@1"}
    assert worst[0] == {
        "arm": "har@1",
        "asset": "SPY",
        "horizon": 1,
        "as_of": str(advance(FIRST, 1)),
        "last_day": str(advance(FIRST, 2)),
        "forecast_vol_pct": 15.9,
        "actual_vol_pct": round(100 * math.sqrt(1e-4 * math.e**2 * 252), 1),
    }


def test_no_forecasts_at_all():
    result = misses.risk([], [])
    assert result["arms"] == result["flagged"] == result["worst"] == []
    assert result["note"].startswith("It is too early")


def round_of(count=100, at=0, unknown=()):
    """Scores fall with the number. Stock i earns i percent, minus 50."""
    forecasts, outcomes = [], []
    for i in range(count):
        q = question(f"T{i:03d}", at, 20, "rank")
        forecasts.append(forecast(q, 1 - i / count, ARM, {"cost_bp": 10.0}))
        if i not in unknown:
            outcomes.append(outcome(q, (i - 50) / 100))
    return forecasts, outcomes


def companies(count=100):
    return {
        f"T{i:03d}": {"sic": "3571" if i < 5 else "6021", "group": "large"}
        for i in range(count)
    }


def test_worst_picks_and_best_misses_of_a_round(monkeypatch):
    monkeypatch.setattr(misses, "SHOWN", 3)
    result = misses.picks(*round_of(), companies())
    (found,) = result["rounds"]
    # The average of 0 to 99 percent, minus 50, is -0.5 percent.
    assert found["start"] == str(FIRST) and found["everyone"] == -0.005
    assert found["looked_at"] == 100
    # The best tenth is T000 to T009, and the lowest fifth T080 to T099.
    assert [s["ticker"] for s in found["worst_chosen"]] == ["T000", "T001", "T002"]
    assert [s["ticker"] for s in found["best_low"]] == ["T099", "T098", "T097"]
    assert found["worst_chosen"][0] == {
        "ticker": "T000",
        "sector": "Technology",
        "group": "large",
        "score": 1.0,
        "return": -0.5,
        "against_everyone": -0.495,
    }
    # Five chosen are technology, at -50 to -46 percent. Five are banks.
    assert found["sectors"] == [
        {"sector": "Banks", "chosen": 5, "against_everyone": -0.425},
        {"sector": "Technology", "chosen": 5, "against_everyone": -0.475},
    ]
    assert "extremes" in result["note"]


def test_the_lists_are_ten_long_and_stay_inside_their_side():
    (found,) = misses.picks(*round_of(200), companies(200))["rounds"]
    assert len(found["worst_chosen"]) == len(found["best_low"]) == 10
    assert found["worst_chosen"][-1]["ticker"] == "T009"
    assert found["best_low"][-1]["ticker"] == "T190"
    (found,) = misses.picks(*round_of(40), {})["rounds"]
    assert [s["ticker"] for s in found["best_low"]] == [
        f"T{i:03d}" for i in range(39, 31, -1)
    ]
    assert found["worst_chosen"][0]["sector"] is None and found["sectors"] == []


def test_a_sector_needs_five_chosen_stocks():
    names = companies()
    names["T004"]["sic"] = "6021"
    (found,) = misses.picks(*round_of(), names)["rounds"]
    assert [s["sector"] for s in found["sectors"]] == ["Banks"]


def test_other_arms_do_not_touch_the_stock_score():
    forecasts, outcomes = round_of()
    other = [
        forecast(f.body.question, float(i), "another_rank")
        for i, f in enumerate(forecasts)
    ]
    alone = misses.picks(forecasts, outcomes, companies())
    assert misses.picks([*forecasts, *other], outcomes, companies()) == alone


def test_an_older_version_of_the_score_is_left_out():
    forecasts, outcomes = round_of()
    old = [
        Recorded[Forecast](
            at=NOW,
            body=f.body.model_copy(update={"version": "0", "value": 1 - f.body.value}),
        )
        for f in forecasts
    ]
    alone = misses.picks(forecasts, outcomes, companies())
    assert misses.picks([*forecasts, *old], outcomes, companies()) == alone


def test_an_unfinished_round_is_not_read():
    result = misses.picks(*round_of(unknown=range(6)), companies())
    assert result["rounds"] == []
    assert result["note"] == "No round of the stock score is finished yet."
