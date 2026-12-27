"""The daily earnings run, from filings to scored outcomes, with nothing real."""

import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
import requests
from test_reader import BODY, SPEC, Fake, reply
from trading_days import window

from archer.events import earnings as study
from archer.events.edgar import Filing
from archer.forecasts import earnings, rank
from archer.forecasts.log import Forecast, ForecastLog, Outcome, Question, Recorded
from archer.reader.calls import Calls, NotCharged
from archer.sessions import advance, market_hours

DAYS = window(date(2027, 6, 30), 260)
FILED = date(2027, 1, 28)
SESSION = date(2027, 1, 29)
PAGE = f"<html><body><p>{BODY}</p></body></html>"


def evening(day, hours=2):
    return market_hours(day)[1] + timedelta(hours=hours)


def prices(symbol):
    rng = np.random.default_rng(sum(map(ord, symbol)))
    size = 0.0005 if symbol == "SPY" else 0.01
    move = rng.normal(0, size, len(DAYS))
    close = 100 * np.exp(move.cumsum())
    opened = close / np.exp(move)
    return pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close) * 1.001,
            "Low": np.minimum(opened, close) * 0.999,
            "Close": close,
            "Adj Close": close,
            "Volume": 1e6,
        },
        index=pd.DatetimeIndex(DAYS),
    )


class Sec:
    """Three companies. One files earnings after the close on January 28."""

    def __init__(self):
        self.scans, self.page, self.broken = 0, PAGE, set()
        self.dates = {"AAA": [FILED], "BBB": [date(2026, 11, 3)], "FOR": []}

    def companies(self):
        return [{"cik_str": i, "ticker": t} for i, t in enumerate(self.dates, 1)]

    def filings(self, cik, ticker, archive=True):
        assert not archive
        self.scans += 1
        if ticker in self.broken:
            raise requests.ConnectionError
        for n, day in enumerate(self.dates[ticker]):
            yield Filing(
                cik=cik,
                ticker=ticker,
                accession=f"{cik}-{n}",
                accepted=f"{day}T17:00:00.000Z",
                items=("2.02", "9.01"),
                url="https://www.sec.gov/x/main.htm",
            )

    def exhibit(self, filing):
        if isinstance(self.page, Exception):
            raise self.page
        return self.page


@pytest.fixture
def go(tmp_path, monkeypatch):
    def feed(names, sessions):
        first, last = str(sessions[0]), str(sessions[-1])
        return {name: prices(name).loc[first:last] for name in names}

    monkeypatch.setattr(earnings, "download", feed)
    sec = Sec()

    def run(moment, model, budget=1.0):
        clock = lambda: moment  # noqa: E731
        calls = Calls(tmp_path / "calls.jsonl", monthly_usd=budget, clock=clock)
        return earnings.run(
            tmp_path, edgar=sec, model=model, calls=calls, clock=clock, count=2, step=1
        )

    run.sec, run.root = sec, tmp_path
    return run


def rows(root):
    return ForecastLog(root / "forecasts.sqlite").read()


def test_release_is_answered_after_the_reaction_and_settled_a_month_later(go):
    # On the evening of the filing the market has not reacted yet.
    early = go(evening(FILED), Fake())
    assert early["releases"] == 0 and early["recorded"] == 0
    report = go(evening(SESSION), Fake(reply()))
    assert (report["releases"], report["recorded"]) == (1, 4)
    assert not report["problems"] and not report["missed_deadline"]
    forecasts, _ = rows(go.root)
    assert {f.body.arm for f in forecasts} == {
        "surprise",
        "ai_checklist",
        "ai_direct",
        "rule_and_ai",
    }
    assert {f.body.question for f in forecasts} == {
        Question(asset="AAA", target="rank", horizon=21, as_of=SESSION)
    }
    by_arm = {f.body.arm: f.body for f in forecasts}
    rule = by_arm["surprise"].value
    assert by_arm["rule_and_ai"].value == pytest.approx(
        (np.clip(rule, -3, 3) / 3 + 1) / 2
    )
    assert by_arm["surprise"].evidence == ("1-0",)
    assert sum(f.body.cost_usd for f in forecasts) == pytest.approx(0.002)
    # Later tries do nothing and pay nothing.
    again = go(evening(SESSION, 5), Fake())
    assert again["recorded"] == 0 and len(rows(go.root)[0]) == 4

    last = advance(SESSION, 21)
    assert go(evening(advance(SESSION, 20)), Fake())["settled"] == 0
    assert go(evening(last), Fake())["settled"] == 1
    (outcome,) = rows(go.root)[1]
    own, market = prices("AAA"), prices("SPY")
    first = pd.Timestamp(advance(SESSION, 1))
    expected = [
        f.loc[str(last), "Close"] / f.loc[first, "Open"] - 1 for f in (own, market)
    ]
    assert outcome.body.value == pytest.approx(expected[0] - expected[1])


def test_live_rule_equals_the_historical_study(go):
    go(evening(SESSION), Fake(reply()))
    live = next(f.body for f in rows(go.root)[0] if f.body.arm == "surprise")
    filing = [{"ticker": "AAA", "accepted": f"{FILED}T17:00:00.000Z"}]
    frames = {n: prices(n) for n in ("SPY", "AAA")}
    table = study.events(filing, frames, DAYS, study.Counter())
    assert table.iloc[0]["session"] == pd.Timestamp(SESSION)
    assert live.value == pytest.approx(table.iloc[0]["surprise"])


def test_trouble_with_the_ai_never_stops_the_rule(go):
    first = go(evening(SESSION), Fake(NotCharged("The provider answered 529.")))
    assert (first["recorded"], first["failed"]) == (1, 3)
    second = go(evening(SESSION, 4), Fake(reply()), budget=0.0)
    assert (second["recorded"], second["failed"]) == (0, 3)
    third = go(evening(SESSION, 6), Fake(reply()))
    assert (third["recorded"], third["failed"]) == (3, 0)


def test_unreadable_release_is_an_abstention(go):
    go.sec.page = None
    report = go(evening(SESSION), Fake())
    assert (report["recorded"], report["abstained"]) == (1, 3)
    assert go(evening(SESSION, 5), Fake())["abstained"] == 0
    reasons = {f.body.reason for f in rows(go.root)[0] if f.body.status == "abstain"}
    assert reasons == {"No press release attached."}


def test_nothing_is_paid_or_recorded_after_the_open(go):
    late = market_hours(advance(SESSION, 1))[0] + timedelta(minutes=1)
    model = Fake()
    report = go(late, model)
    assert report["missed_deadline"] and report["recorded"] == 0
    assert model.prompts == [] and rows(go.root)[0] == []


def test_failed_scan_is_repeated_and_a_finished_one_is_not(go):
    go.sec.broken = {"BBB"}
    # The first run also builds the fixed list of companies.
    with pytest.raises(requests.ConnectionError):
        go(evening(SESSION), Fake(reply()))
    go.sec.broken = set()
    assert not go(evening(SESSION), Fake(reply()))["problems"]
    before = go.sec.scans
    go(evening(SESSION, 5), Fake())
    assert go.sec.scans == before
    go.sec.broken = {"BBB"}
    later = go(evening(advance(SESSION, 1)), Fake())
    assert later["problems"] == ["BBB: ConnectionError"]
    go.sec.broken = set()
    assert not go(evening(advance(SESSION, 1), 5), Fake())["problems"]


def test_reading_is_saved_for_later_study(go):
    go(evening(SESSION), Fake(reply()))
    (saved,) = [
        json.loads(x) for x in (go.root / "readings.jsonl").read_text().splitlines()
    ]
    assert saved["accession"] == "1-0" and saved["model"]["name"] == SPEC.name
    assert len(saved["answers"]) == 13


def book(skill, months=8, size=60, seed=1):
    """One arm knows part of the outcome. The other guesses."""
    rng = np.random.default_rng(seed)
    at = datetime(2027, 1, 1, tzinfo=UTC)
    months_at = sorted({(d.year, d.month) for d in DAYS[60:]})
    forecasts, outcomes = [], []
    for m in range(months):
        for n in range(size):
            as_of = [d for d in DAYS if (d.year, d.month) == months_at[m]][9]
            q = Question(asset=f"S{n}", target="rank", horizon=21, as_of=as_of)
            value = float(rng.normal(0, 0.1))
            outcomes.append(Recorded(at=at, body=Outcome(question=q, value=value)))
            for arm, known in (("smart", skill), ("dull", 0.0)):
                answer = known * value * 10 + float(rng.normal())
                forecasts.append(
                    Recorded(
                        at=at,
                        body=Forecast(
                            question=q,
                            arm=arm,
                            version="1",
                            status="ok",
                            value=answer,
                            features={"cost_bp": 25.0},
                            code_sha256="x",
                        ),
                    )
                )
    return rank.answers(forecasts, outcomes)


def test_rank_score_finds_skill_and_charges_costs():
    got = rank.score(book(2.0), "dull@1", "smart@1")
    assert got["releases"] == 480 and got["months"] == 8
    assert got["smart@1"]["rank_correlation"] > 0.7
    assert abs(got["dull@1"]["rank_correlation"]) < 0.15
    assert got["range_bp"][0] > 0
    free = book(2.0).assign(cost=0.0)
    before = rank.score(free, "dull@1", "smart@1")["smart@1"]
    after = got["smart@1"]
    drop = before["top_fifth_after_costs_bp"] - after["top_fifth_after_costs_bp"]
    assert drop == pytest.approx(25)


def test_rank_score_stays_quiet_when_it_should():
    lucky = [rank.score(book(0.0, seed=s), "dull@1", "smart@1") for s in range(20)]
    assert sum(r["range_bp"][0] > 0 for r in lucky) <= 2
    short = rank.score(book(2.0, months=3), "dull@1", "smart@1")
    assert "range_bp" not in short and "No range" in short["note"]
    assert rank.score(book(2.0, size=5), "dull@1", "smart@1")["releases"] > 0
    assert rank.score(book(2.0, size=2), "dull@1", "smart@1")["releases"] == 0
    assert rank.score(book(2.0), "dull@1", "unknown@1") == {"releases": 0}


def test_only_releases_answered_by_both_count():
    table = book(2.0)
    table.loc[table.index[:100], "dull@1"] = np.nan
    assert rank.score(table, "dull@1", "smart@1")["releases"] == 380
