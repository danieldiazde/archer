import json
import sqlite3
import sys
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest
from trading_days import window

from archer.forecasts import __main__ as cli
from archer.forecasts import daily
from archer.forecasts.arms import ARMS, History
from archer.forecasts.log import Forecast, ForecastLog, Outcome, Question
from archer.forecasts.score import compare, coverage
from archer.models.dataset import add_vol_targets, build_har_inputs
from archer.models.log_har import LogHARForecaster
from archer.sessions import advance, market_hours

DAY = date(2025, 1, 2)
CORE = 6
PER_ASSET = len(daily.HORIZONS) * sum(len(arms) for arms in ARMS.values())


def prices(symbol, sessions):
    """The same path however far it is requested, so later runs extend earlier ones."""
    days = window(date(2025, 3, 31), 2600)
    rng = np.random.default_rng(sum(map(ord, symbol)))

    spread = 0.008 * np.exp(0.5 * np.sin(np.arange(len(days)) / 40))
    gap, move = rng.normal(0, spread / 2), rng.normal(0.0003, spread)
    close = 100 * np.exp((gap + move).cumsum())
    opened = close / np.exp(move)
    wiggle = np.abs(rng.normal(0, spread)) + 0.0005
    frame = pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close) * (1 + wiggle),
            "Low": np.minimum(opened, close) * (1 - wiggle),
            "Close": close,
            "Adj Close": close,
            "Volume": 1000000,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        },
        index=pd.DatetimeIndex(days),
    )
    if symbol == daily.VIX:
        frame["Close"] = 1600 * spread
        frame["Volume"] = 0
    return frame.loc[pd.DatetimeIndex(sessions)]


def feed(symbols, sessions):
    return {s: prices(s, sessions) for s in symbols}


def evening(day):
    return market_hours(day)[1] + pd.Timedelta(hours=4).to_pytimedelta()


@pytest.fixture
def go(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "download", feed)
    monkeypatch.setattr(daily, "START", date(2017, 1, 3))

    def step(now):
        moment = evening(now) if type(now) is date else now
        return daily.run(tmp_path, clock=lambda: moment)

    step.path = tmp_path / "forecasts.sqlite"
    step.read = lambda: ForecastLog(step.path).read()
    return step


def test_repeat_is_harmless_and_a_missed_day_is_only_a_gap(go):
    first = go(DAY)
    assert (first["recorded"], first["failed"], first["settled"]) == (108, 0, 0)
    assert first["recorded"] == CORE * PER_ASSET
    assert go(DAY)["recorded"] == 0
    skipped = advance(DAY, 1)
    third = go(advance(skipped, 1))
    assert third["recorded"] == 108
    # The next-day questions from the first run are now answered.
    assert third["settled"] == CORE * len(ARMS)
    forecasts, _ = go.read()
    assert len(forecasts) == 216
    assert coverage(forecasts)["har@1"] == {
        "ok": 36,
        "abstain": 0,
        "failed": 0,
        "missed_sessions": 1,
    }


def test_an_asset_that_left_the_list_is_still_settled(go, monkeypatch):
    assert daily.ASSETS == ("SPY", "EFA", "EEM", "IEF", "GLD", "DBC")
    monkeypatch.setattr(daily, "ASSETS", ("SPY", "OLD"))
    go(DAY)
    monkeypatch.setattr(daily, "ASSETS", ("SPY",))
    assert go(advance(DAY, 1))["settled"] == 2 * len(ARMS)
    _, outcomes = go.read()
    assert {o.body.question.asset for o in outcomes} == {"SPY", "OLD"}


def test_late_run_settles_but_never_backdates(go):
    go(DAY)
    after = advance(DAY, 2)
    bell = market_hours(advance(after, 1))[0]
    late = go(bell)
    assert late["session"] == str(after)
    assert late["missed_deadline"] and late["recorded"] == 0
    assert late["settled"] == CORE * len(ARMS)
    forecasts, _ = go.read()
    assert {f.body.question.as_of for f in forecasts} == {DAY}


def test_outcomes_match_the_prices_and_ignore_a_jump_before_the_open(go, monkeypatch):
    target = advance(DAY, 1)

    def jump(symbols, sessions):
        """News doubles the price overnight. Nobody could trade before the open."""
        frames = feed(symbols, sessions)
        spy = frames["SPY"]
        after = spy.index >= pd.Timestamp(target)
        spy.loc[after, ["Open", "High", "Low", "Close", "Adj Close"]] *= 2
        return frames

    go(DAY)
    monkeypatch.setattr(daily, "download", jump)
    go(target)
    _, outcomes = go.read()
    found = {
        o.body.question.target: o.body.value
        for o in outcomes
        if o.body.question.asset == "SPY"
    }
    bars = jump(["SPY"], (DAY, target))["SPY"]
    old, new = bars.iloc[0], bars.iloc[1]
    assert found["return"] == pytest.approx(np.log(new.Close / new.Open))
    assert abs(found["return"]) < 0.1
    intraday = 0.5 * np.log(new.High / new.Low) ** 2
    intraday -= (2 * np.log(2) - 1) * np.log(new.Close / new.Open) ** 2
    overnight = np.log(new.Open / old.Close) ** 2
    assert overnight > 0.4
    assert found["variance"] == pytest.approx(overnight + intraday)


def test_one_bad_asset_or_missing_vix_stays_contained(go, monkeypatch):
    def broken(symbols, sessions):
        frames = feed([s for s in symbols if s != daily.VIX], sessions)
        frames["GLD"].iloc[-1, 0] = np.nan
        return frames

    monkeypatch.setattr(daily, "download", broken)
    report = go(DAY)
    assert set(report["problems"]) == {"GLD", daily.VIX}
    # Five healthy assets lose only the arm that reads the VIX.
    assert report["recorded"] == 5 * (PER_ASSET - 3)
    # A retry before the deadline fills in what failed.
    monkeypatch.setattr(daily, "download", feed)
    retry = go(DAY)
    assert (retry["recorded"], retry["failed"]) == (PER_ASSET + 5 * 3, 0)
    assert coverage(go.read()[0])["log_har_vix@1"]["failed"] == 0


@pytest.mark.parametrize("target", ["variance", "return"])
def test_future_prices_never_change_an_answer(target):
    days = window(date(2025, 3, 31), 1300)
    origin = pd.Timestamp(days[-30])
    frame, vix = prices("SPY", days), prices(daily.VIX, days)["Close"]
    later = frame.copy()
    shocked = later.index > origin
    later.loc[shocked, ["Open", "High", "Low", "Close", "Adj Close"]] *= 1.7
    later_vix = vix.where(vix.index <= origin, 9.0)
    a = History.build(frame, (vix / 100) ** 2 / 252)
    b = History.build(later, (later_vix / 100) ** 2 / 252)
    for name, arm in ARMS[target].items():
        for horizon in daily.HORIZONS:
            assert arm(a, origin, horizon) == arm(b, origin, horizon), name


def question(day, asset="A", target="variance", horizon=1):
    return Question(asset=asset, target=target, horizon=horizon, as_of=day)


def answer(day, value, arm="base", version="1", **options):
    return Forecast(
        question=question(day, **options),
        arm=arm,
        version=version,
        status="ok",
        value=value,
        code_sha256="x",
    )


def at(path, moment):
    return ForecastLog(path, clock=lambda: moment)


def test_only_the_window_between_two_sessions_is_accepted(tmp_path):
    path = tmp_path / "f.sqlite"
    closed, bell = market_hours(DAY)[1], market_hours(advance(DAY, 1))[0]
    second = pd.Timedelta(seconds=1).to_pytimedelta()
    for moment in (closed - second, bell):
        with pytest.raises(ValueError, match="before the next open"):
            at(path, moment).add_forecasts([answer(DAY, 1e-4)])
    at(path, closed).add_forecasts([answer(DAY, 1e-4)])
    at(path, bell - second).add_forecasts([answer(DAY, 1e-4, arm="other")])
    done = market_hours(advance(DAY, 1))[1]
    result = Outcome(question=question(DAY), value=2e-4)
    with pytest.raises(ValueError, match="not known"):
        at(path, done - second).add_outcomes([result])
    at(path, done).add_outcomes([result])


def test_answers_are_final_and_batches_are_all_or_nothing(tmp_path):
    log = at(tmp_path / "f.sqlite", evening(DAY))
    log.add_forecasts([answer(DAY, 1e-4)])
    with pytest.raises(ValueError, match="Already answered"):
        log.add_forecasts([answer(DAY, 1e-4, arm="new"), answer(DAY, 9e-4)])
    # A new version runs beside the old one.
    log.add_forecasts([answer(DAY, 2e-4, version="2")])
    assert [f.body.version for f in log.read()[0]] == ["1", "2"]


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE rows SET raw = replace(raw, '0.0001', '0.0009') WHERE seq = 1",
        "DELETE FROM rows WHERE seq = 2",
        "UPDATE rows SET key = 'x' WHERE seq = 2",
        "UPDATE rows SET digest = 'x' WHERE seq = 3",
    ],
)
def test_edited_history_is_refused(tmp_path, damage):
    path = tmp_path / "f.sqlite"
    log = at(path, evening(DAY))
    log.add_forecasts([answer(DAY, 1e-4, arm=a) for a in ("a", "b", "c")])
    assert len(log.read()[0]) == 3
    with sqlite3.connect(path) as db:
        db.execute(damage)
    with pytest.raises(ValueError, match="Damaged"):
        log.read()


@pytest.mark.parametrize(
    "bad",
    [
        {"value": None},
        {"value": 0.0},
        {"value": -1e-4},
        {"value": float("nan")},
        {"reason": "why"},
        {"status": "abstain"},
        {"status": "failed", "value": None},
    ],
)
def test_incomplete_answers_are_rejected(bad):
    fields = dict(
        question=question(DAY),
        arm="a",
        version="1",
        status="ok",
        value=1e-4,
        code_sha256="x",
    )
    Forecast(**fields)
    with pytest.raises(ValueError):
        Forecast(**(fields | bad))
    # A negative number is a normal return forecast.
    assert answer(DAY, -0.02, target="return").value == -0.02


def duel(tmp_path, days, assets, good=1.05, bad=2.0):
    """A base arm that is far off and a new arm that is close to the outcome."""
    path, rng = tmp_path / "duel.sqlite", np.random.default_rng(1)
    session = DAY
    for i in range(days):
        rows, results = [], []
        for asset in assets:
            real = 1e-4 * float(np.exp(rng.normal(0, 0.3)))
            rows.append(answer(session, real * bad, asset=asset))
            if i != 1:
                rows.append(answer(session, real * good, arm="new", asset=asset))
            results.append(Outcome(question=question(session, asset=asset), value=real))
        at(path, evening(session)).add_forecasts(rows)
        at(path, evening(advance(session, 1))).add_outcomes(results)
        session = advance(session, 1)
    return ForecastLog(path).read()


def test_comparison_uses_matched_questions_and_counts_days(tmp_path):
    rows = duel(tmp_path, 5, ("A", "B", "C"))
    options = dict(control="base@1", candidate="new@1", target="variance", horizon=1)
    result = compare(*rows, **options)
    assert (result.sessions, result.pairs) == (4, 12)
    assert result.control_loss == pytest.approx(0.5 - np.log(0.5) - 1)
    assert result.candidate_loss == pytest.approx(1 / 1.05 + np.log(1.05) - 1)
    # Five days cannot support a significance claim, whatever the number of assets.
    assert result.p_value is None
    assert compare(*rows, **(options | {"horizon": 5})) is None
    assert compare(rows[0], [], **options) is None


def test_better_arm_wins_with_enough_days_and_the_sign_is_right(tmp_path):
    path, rng, session = tmp_path / "f.sqlite", np.random.default_rng(3), DAY
    for _ in range(62):
        real = 0.01 * float(rng.normal())
        noise = float(rng.normal())
        options = dict(target="return")
        rows = [
            answer(session, real + 0.02 * noise, **options),
            answer(session, real + 0.005 * noise, arm="new", **options),
        ]
        at(path, evening(session)).add_forecasts(rows)
        outcome = Outcome(question=question(session, **options), value=real)
        at(path, evening(advance(session, 1))).add_outcomes([outcome])
        session = advance(session, 1)
    rows = ForecastLog(path).read()
    options = dict(target="return", horizon=1)
    won = compare(*rows, control="base@1", candidate="new@1", **options)
    lost = compare(*rows, control="new@1", candidate="base@1", **options)
    assert won.improvement_pct > 80 and won.p_value < 0.01
    assert lost.improvement_pct < 0 and lost.p_value == pytest.approx(won.p_value)


def test_log_har_live_answer_uses_only_complete_labels(tmp_path):
    days = window(date(2025, 3, 31), 900)
    frame = prices("SPY", days)
    vix = (prices(daily.VIX, days)["Close"] / 100) ** 2 / 252
    history = History.build(frame, vix)
    inputs = build_har_inputs(
        variance=history.variance, as_of=history.variance.index[-1]
    )
    cutoff = inputs.index[-40]
    for implied in (None, vix):
        model = LogHARForecaster(implied=implied)
        model.fit_supervised(add_vol_targets(inputs.loc[:cutoff], horizon=5))
        design = model._design(inputs.loc[[cutoff]])
        expected = model.scale_ * np.exp(design @ model.coefficients_)[0]
        live = LogHARForecaster(implied=implied).forecast_as_of(
            variance=history.variance, as_of=cutoff, horizon=5
        )
        assert live == pytest.approx(expected)


def test_log_har_corrects_the_level_and_refuses_gaps():
    days = pd.bdate_range("2015-01-01", periods=1500)
    rng = np.random.default_rng(0)
    variance = pd.Series(np.exp(rng.normal(-9, 1, 1500)), days)
    inputs = build_har_inputs(variance=variance, as_of=days[-1])
    train = add_vol_targets(inputs.loc[: days[1000]], horizon=1)
    later = add_vol_targets(inputs.loc[days[1001] :], horizon=1)
    model = LogHARForecaster()
    model.fit_supervised(train)
    forecast = model.scale_ * np.exp(model._design(later.X) @ model.coefficients_)
    # Without the correction this ratio would be near exp(0.5), or 1.65.
    assert (later.y / forecast).mean() == pytest.approx(1, abs=0.2)
    holes = LogHARForecaster(implied=variance.drop(days[500]))
    with pytest.raises(ValueError, match="Missing"):
        holes.fit_supervised(train)
    LogHARForecaster().fit_supervised(add_vol_targets(inputs.iloc[-253:], horizon=1))
    with pytest.raises(ValueError, match="252"):
        LogHARForecaster().fit_supervised(add_vol_targets(inputs[-252:], horizon=1))


def test_the_nightly_series_keeps_its_fixed_numbers():
    # Another number would start another experiment under the old name.
    assert daily.HORIZONS == (1, 5, 21)
    days = window(date(2025, 3, 31), 2)
    levels = pd.DataFrame({"Close": 20.0}, index=pd.DatetimeIndex(days))
    # The VIX speaks of 30 calendar days, which hold 21 sessions.
    by_hand = 0.2**2 * 30 / 365 / 21
    np.testing.assert_allclose(daily._implied(levels, days), by_hand)


def test_command_line_reports_scores_and_incomplete_days(tmp_path, monkeypatch, capsys):
    duel(tmp_path, 4, ("A",))
    (tmp_path / "duel.sqlite").rename(tmp_path / "forecasts.sqlite")

    def call(*args):
        monkeypatch.setattr(sys, "argv", ["forecasts", str(tmp_path), *args])
        cli.main()
        return json.loads(capsys.readouterr().out)

    shown = call("score", "base@1", "new@1")
    assert shown["coverage"]["base@1"]["ok"] == 4
    assert shown["comparisons"][0]["improvement_pct"] > 90
    with pytest.raises(SystemExit):
        call("score", "base@1", "typo@1")
    report = {"failed": 0, "missed_deadline": False, "problems": {}}
    monkeypatch.setattr(cli, "run", lambda *a, **k: report)
    assert call("run") == report
    report["problems"] = {"GLD": "No provider data."}
    with pytest.raises(SystemExit) as stop:
        call("run")
    assert stop.value.code == 1


def test_clock_must_know_its_time_zone(tmp_path):
    log = at(tmp_path / "f.sqlite", datetime(2025, 1, 2, 22))
    with pytest.raises((TypeError, ValueError)):
        log.add_forecasts([answer(DAY, 1e-4)])
    at(tmp_path / "f.sqlite", datetime(2025, 1, 2, 22, tzinfo=UTC)).add_forecasts(
        [answer(DAY, 1e-4)]
    )
