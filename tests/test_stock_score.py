"""The fixed stock formula and its four-weekly record, with nothing real."""

import json
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from test_crowd import DAYS, INDEX, PRICES, close, prices

from archer.companies.score import OTHER, PARTS, score, sector
from archer.companies.table import FIELDS
from archer.forecasts import stocks
from archer.forecasts.log import ForecastLog
from archer.sessions import advance, market_hours

AT = 600
DAY = DAYS[AT]
END = AT + stocks.HORIZON


def table(count=60, seed=5):
    rng = np.random.default_rng(seed)
    rows = {
        "ticker": [f"T{i:03d}" for i in range(count)],
        "cik": range(1, count + 1),
        "sic": ["3571" if i % 2 else "6021" for i in range(count)],
        "group": ["large", "middle", "small"] * (count // 3),
        "assets": rng.uniform(50, 100, count),
        "assets_before": rng.uniform(50, 100, count),
        "market_cap": rng.uniform(50, 100, count),
        "year_return": rng.normal(0, 0.3, count),
    }
    for key in ("net_income", "operating_cash", "equity", "gross_profit"):
        rows[key] = rng.uniform(1, 20, count)
    return pd.DataFrame(rows)


def test_sectors():
    assert sector("7372") == "Technology" and sector("2834") == "Health"
    assert sector("6798") == "Real estate" and sector("6021") == "Banks"
    assert sector("6211") == "Finance and insurance"
    assert sector("") == sector(None) == sector("9999") == OTHER


@pytest.mark.parametrize(
    ("change", "part"),
    [
        ({"year_return": 9.0}, "trend"),
        ({"net_income": 90, "operating_cash": 90, "equity": 90}, "cheapness"),
        ({"gross_profit": 90, "operating_cash": 90}, "profitability"),
        # Assets that shrank rank best, and those that doubled worst.
        ({"assets_before": 5000}, "careful_growth"),
    ],
)
def test_each_part_rewards_the_right_side(change, part):
    data = table()
    before = score(data)
    for key, value in change.items():
        data[key] = data[key].astype(float)
        data.loc[4, key] = value
    after = score(data)
    best = after[after["sector"] == after.loc[4, "sector"]][part].max()
    assert after.loc[4, part] == best > before.loc[4, part]
    assert after.loc[4, "score"] > before.loc[4, "score"]
    assert after.loc[4, "score"] == pytest.approx(after.loc[4, list(PARTS)].mean())


def test_companies_are_compared_only_inside_their_industry():
    data = table()
    # All banks look ten times cheaper. That says nothing about one bank.
    richer = data.copy()
    banks = richer["sic"] == "6021"
    richer.loc[banks, ["net_income", "operating_cash", "equity"]] *= 10
    richer.loc[banks, "gross_profit"] *= 10
    pd.testing.assert_frame_equal(score(richer), score(data))
    # A small industry joins the rest.
    data.loc[:2, "sic"] = "4911"
    assert set(score(data).loc[:2, "sector"]) == {OTHER}


def test_missing_figures_are_never_guessed():
    data = table()
    data.loc[0, "market_cap"] = np.nan
    data.loc[1, "assets_before"] = np.nan
    data.loc[2, "gross_profit"] = np.nan
    data.loc[3, ["net_income", "equity"]] = np.nan
    found = score(data)
    assert found["score"].isna().tolist()[:5] == [True, True, False, True, False]
    assert found["score"].notna().sum() == 57


def test_formula_accepts_the_table_as_saved(tmp_path):
    data = table().reindex(columns=FIELDS)
    data["name"], data["industry"] = "Name", "Industry"
    data.to_csv(tmp_path / "table.csv", index=False)
    read = pd.read_csv(tmp_path / "table.csv", dtype={"sic": str})
    pd.testing.assert_series_equal(score(read)["score"], score(data)["score"])


@pytest.fixture
def go(tmp_path, monkeypatch):
    data = table()
    frames = {t: prices(50 + i, 0.005) for i, t in enumerate(data["ticker"])}
    frames["SPY"] = prices(1, 0.002)

    def feed(symbols, sessions):
        first, last = str(sessions[0]), str(sessions[-1])
        return {n: frames[n].loc[first:last].copy() for n in symbols if n in frames}

    monkeypatch.setattr(stocks, "download", feed)

    class Go:
        root = tmp_path

        @staticmethod
        def clock(at, hours=2):
            return lambda: close(at) + timedelta(hours=hours)

        def record(self, at=AT, hours=2):
            return stocks.record(
                tmp_path, data, session=DAYS[at], clock=self.clock(at, hours)
            )

        def follow(self, at):
            return stocks.follow(tmp_path, clock=self.clock(at))

        def log(self, at=AT):
            return ForecastLog(tmp_path / "forecasts.sqlite", clock=self.clock(at))

        def results(self):
            return {o.body.question.asset: o.body.value for o in self.log().read()[1]}

    go = Go()
    go.frames, go.data = frames, data
    return go


def gain(frame, end=END):
    """From the next open to a close."""
    return frame["Close"].iloc[end] / frame["Open"].iloc[AT + 1] - 1


def test_scores_are_locked_and_later_compared_with_the_index(go):
    go.data.loc[7, "market_cap"] = np.nan
    report = go.record()
    assert report["scored"] == 59 and report["abstained"] == 1
    assert len(report["best"]) == 6 and "T007" not in report["best"]
    assert go.follow(AT)["open"] == 0
    assert go.follow(END - 1)["settled"] == 0
    # The company without a score is followed too, for a fair average.
    assert go.follow(END) | {"session": ""} == {
        "session": "",
        "open": 60,
        "settled": 60,
        "from_last_note": [],
        "lost": 0,
        "without_prices": 0,
        "problems": [],
    }
    expected = gain(go.frames["T003"]) - gain(go.frames["SPY"])
    assert go.results()["T003"] == pytest.approx(expected)
    assert go.follow(END + 1)["open"] == 0


def test_nothing_is_recorded_once_the_market_is_open(go):
    hours = (market_hours(DAYS[AT + 1])[0] - close(AT)) / timedelta(hours=1)
    with pytest.raises(ValueError, match="before the next open"):
        go.record(hours=hours)
    assert not go.log().read()[0]


def test_a_new_round_is_due_after_four_weeks_and_only_before_an_open(go):
    log = go.log()
    assert stocks.due(log, close(AT))
    assert not stocks.due(log, market_hours(DAYS[AT + 1])[0])
    go.record()
    assert not stocks.due(log, close(AT + stocks.EVERY - 1))
    assert stocks.due(log, close(AT + stocks.EVERY))


def test_a_stock_that_disappears_keeps_its_last_known_result(go):
    go.record()
    go.frames["T003"].loc[INDEX[AT + 9] :, PRICES] *= 0.1
    go.follow(AT + 10)
    fallen = gain(go.frames["T003"], AT + 10)
    assert fallen < -0.85
    del go.frames["T003"]
    # First it could be a failed download. Later it counts as gone.
    report = go.follow(END)
    assert report["settled"] == 59 and report["from_last_note"] == []
    assert "T003" not in go.results()
    report = go.follow(END + stocks.PATIENCE)
    assert report["from_last_note"] == ["T003"] and report["settled"] == 1
    expected = fallen - gain(go.frames["SPY"])
    assert go.results()["T003"] == pytest.approx(expected)


def test_a_stock_without_a_first_price_does_not_stop_the_others(go):
    go.record()
    go.frames["T003"].loc[INDEX[AT + 1], PRICES] = np.nan
    assert go.follow(AT + 5)["open"] == 60
    notes = json.loads((go.root / "notes" / f"{DAY}.json").read_text())
    assert len(notes) == 59 and "T003" not in notes
    # Nobody could buy it, so it stays unknown.
    assert go.follow(END + stocks.PATIENCE)["settled"] == 59
    assert "T003" not in go.results()


def test_one_bad_download_declares_nobody_gone(go):
    go.record()
    go.follow(AT + 10)
    lost = {t: go.frames.pop(t) for t in list(go.frames)[:20]}
    report = go.follow(END + stocks.PATIENCE)
    assert report["settled"] == 40 and report["from_last_note"] == []
    assert report["problems"] == ["20 stocks have no prices."]
    go.frames |= lost
    assert go.follow(END + stocks.PATIENCE)["settled"] == 20


def test_a_lost_first_price_settles_nobody_from_an_old_note(go):
    go.record()
    go.follow(AT + 5)
    whole = {t: go.frames[t].copy() for t in list(go.frames)[:20]}
    for ticker in whole:
        go.frames[ticker].loc[INDEX[AT + 1], PRICES] = np.nan
    report = go.follow(END + stocks.PATIENCE)
    assert report["settled"] == 40 and report["from_last_note"] == []
    # Once the price is back, the real result counts.
    go.frames |= whole
    assert go.follow(END + stocks.PATIENCE)["settled"] == 20
    ticker = next(iter(whole))
    expected = gain(whole[ticker]) - gain(go.frames["SPY"])
    assert go.results()[ticker] == pytest.approx(expected)


def test_a_gain_that_nobody_earned_does_not_count(go):
    go.record()
    fake = go.frames["T004"]
    fake.loc[INDEX[AT + 12] :, PRICES] *= 200
    fake.loc[INDEX[AT + 12] :, "Volume"] *= 0.5
    go.follow(END)
    assert "T004" not in go.results()
    go.follow(END + stocks.PATIENCE)
    expected = gain(fake, AT + 11) - gain(go.frames["SPY"])
    assert go.results()["T004"] == pytest.approx(expected)


def test_a_result_that_never_comes_is_counted_as_lost(go):
    go.record()
    del go.frames["T005"]
    go.follow(END)
    assert go.follow(END + stocks.GIVE_UP - 1)["open"] == 1
    report = go.follow(END + stocks.GIVE_UP)
    assert report["open"] == 0 and report["lost"] == 1


def test_rounds_charge_costs_and_compare_with_everyone(go):
    go.record()
    go.follow(END)
    go.record(at=END)
    lines = stocks.rounds(*go.log().read())
    assert len(lines) == 1
    line, results = lines.iloc[0], go.results()
    scores = score(go.data).set_index("ticker")
    best = scores["score"].sort_values(ascending=False).index[:6]
    cost = {"large": 10, "middle": 25, "small": 60}
    paid = np.mean([cost[scores.loc[t, "group"]] for t in best]) / 1e4
    assert line["chosen"] == pytest.approx(np.mean([results[t] for t in best]))
    assert line["everyone"] == pytest.approx(np.mean(list(results.values())))
    assert line["against_index"] == pytest.approx(line["chosen"] - paid)
    against = line["chosen"] - paid - line["everyone"]
    assert line["against_everyone"] == pytest.approx(against)
    # The same stocks are chosen again, so nothing is traded.
    go.follow(END + stocks.HORIZON)
    lines = stocks.rounds(*go.log().read())
    assert len(lines) == 2 and lines.iloc[1]["cost"] == 0


def test_an_unfinished_round_is_not_shown(go):
    go.record()
    for name in list(go.frames)[:10]:
        go.frames[name].loc[INDEX[END], PRICES] = np.nan
    assert go.follow(END)["settled"] == 50
    assert stocks.rounds(*go.log().read()).empty


def test_summary_shows_a_range_only_after_enough_rounds():
    rng = np.random.default_rng(1)

    def lines(count):
        keys = ("against_index", "against_everyone", "order")
        return pd.DataFrame({k: rng.normal(0.01, 0.01, count) for k in keys})

    assert stocks.summary(pd.DataFrame()) == {"rounds": 0}
    assert "low" not in stocks.summary(lines(stocks.ROUNDS - 1))["order"]
    found = stocks.summary(lines(stocks.ROUNDS))["order"]
    assert found["low"] < found["mean"] < found["high"]


def test_notes_are_readable_and_newest_wins(go):
    go.record()
    go.follow(AT + 5)
    go.follow(AT + 10)
    notes = json.loads((go.root / "notes" / f"{DAY}.json").read_text())
    assert notes["T001"][0] == str(DAYS[AT + 10])
    assert notes["T001"][1] == pytest.approx(gain(go.frames["T001"], AT + 10))
    assert advance(DAY, stocks.HORIZON) == DAYS[END]
