"""The nightly crowd warning, from prices to scored outcomes, with nothing real."""

import json
from collections import Counter
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
import requests
from test_crowd import DAYS, INDEX, NAMES, close, jump, world

from archer.data.daily import fill_last_close
from archer.events import crowd as study
from archer.events.edgar import Filing
from archer.forecasts import crowd
from archer.forecasts.log import ForecastLog
from archer.sessions import market_hours

AT = 500
DAY = DAYS[AT]


class Sec:
    def __init__(self, filed=(), broken=()):
        self.filed, self.broken, self.asked = dict(filed), set(broken), []

    def filings(self, cik, ticker, archive=True):
        assert not archive
        self.asked.append(ticker)
        if ticker in self.broken:
            raise requests.ConnectionError
        for n, moment in enumerate(self.filed.get(ticker, [])):
            yield Filing(
                cik=cik,
                ticker=ticker,
                accession=f"{ticker}-{n}",
                accepted=moment.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                items=("8.01",),
                url="u",
            )


@pytest.fixture
def go(tmp_path, monkeypatch):
    frames = world()
    rows = [{"cik": i, "ticker": n, "used": True} for i, n in enumerate(NAMES)]
    rows.append({"cik": 99, "ticker": "OLD", "used": False})
    (tmp_path / "companies.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows)
    )

    def run(at, sec=None, blank=False, hours=2, gone=()):
        assert (tmp_path / "companies.jsonl").exists()
        moment = close(at) + timedelta(hours=hours)
        truth = {n: float(f["Close"].iloc[at]) for n, f in frames.items()}

        def feed(symbols, sessions):
            assert "OLD" not in symbols
            first, last = str(sessions[0]), str(sessions[-1])
            found = {
                n: frames[n].loc[first:last].copy() for n in symbols if n not in gone
            }
            for frame in found.values():
                frame[["Dividends", "Stock Splits"]] = 0.0
            for frame in found.values() if blank else ():
                frame.loc[frame.index[-1], ["Close", "Adj Close"]] = np.nan
            return found

        quoted = []

        def fill(some, sessions):
            def quote(symbol):
                quoted.append(symbol)
                return truth[symbol], close(at)

            return fill_last_close(some, sessions, quote)

        monkeypatch.setattr(crowd, "download", feed)
        monkeypatch.setattr(crowd, "fill_last_close", fill)
        report = crowd.run(tmp_path, edgar=sec or Sec(), clock=lambda: moment)
        return report | {"quoted": quoted}

    run.frames, run.root = frames, tmp_path
    return run


def read(go):
    return ForecastLog(go.root / "forecasts.sqlite").read()


def test_quiet_night_asks_nobody_and_is_complete(go):
    sec = Sec()
    report = go(AT, sec)
    assert (report["recorded"], report["failed"], report["problems"]) == (0, 0, [])
    assert report["companies"] == 30 and sec.asked == []


def test_only_the_unexplained_jump_is_warned(go):
    for name in ("N03", "N04", "N05"):
        jump(go.frames[name], AT, 0.15)
    jump(go.frames["N06"], AT, -0.15)
    sec = Sec(
        {
            "N04": [close(AT - 1) + timedelta(hours=1), close(AT - 40)],
            # Filed an hour after the close. The warning could not know it.
            "N05": [close(AT) + timedelta(hours=1)],
        }
    )
    report = go(AT, sec)
    assert report["warned"] == ["N03", "N05"] and report["explained"] == ["N04"]
    assert sec.asked == ["N03", "N04", "N05"]
    bodies = {f.body.question.asset: f.body for f in read(go)[0]}
    assert bodies["N03"].value == crowd.WARNED < 0 == bodies["N04"].value
    assert bodies["N04"].evidence == ("N04-0",) and bodies["N03"].evidence == ()
    assert bodies["N03"].question.target == "peers"
    # Later tries change nothing.
    again = go(AT, Sec(), hours=6)
    assert again["recorded"] == 0 and len(read(go)[0]) == 3


def test_blank_closes_are_filled_only_for_busy_stocks(go):
    jump(go.frames["N03"], AT, 0.15)
    report = go(AT, blank=True)
    assert report["warned"] == ["N03"] and report["problems"] == []
    assert sorted(report["quoted"]) == ["N03", "SPY"]


def test_live_warning_and_outcome_equal_the_study(go):
    jump(go.frames["N03"], AT, 0.15)
    go(AT)
    assert go(AT + 21)["settled"] == 0
    report = go(AT + 22)
    assert report["settled"] == 1 and report["unsettled"] == []
    data = study.panels(go.frames, INDEX)
    table = study.events(data, [], INDEX)
    table = table[(table["at"] == AT) & (table["ticker"] == "N03")]
    expected = study.edges(data, table, 21, Counter()).iloc[0]
    forecasts, (outcome,) = read(go)
    assert outcome.body.value == pytest.approx(expected)
    result = crowd.score(forecasts, [outcome])
    assert result["warned"]["events"] == 1 and result["explained"]["events"] == 0
    assert result["warned"]["mean_bp"] == pytest.approx(1e4 * expected, abs=0.1)
    assert "low_bp" not in result["warned"]


def test_stock_that_stops_trading_stays_unsettled(go):
    jump(go.frames["N03"], AT, 0.15)
    go(AT)
    go.frames["N03"].iloc[AT + 10 :, :5] = np.nan
    report = go(AT + 22)
    assert report["settled"] == 0 and report["unsettled"] == [f"N03 {DAY}"]


def test_sec_trouble_is_retried(go):
    jump(go.frames["N03"], AT, 0.15)
    first = go(AT, Sec(broken=["N03"]))
    assert (first["recorded"], first["failed"]) == (0, 1)
    second = go(AT, hours=6)
    assert (second["recorded"], second["failed"]) == (1, 0)


def test_missing_prices_are_reported(go):
    jump(go.frames["N03"], AT, 0.15)
    report = go(AT, gone=NAMES[10:12])
    assert report["problems"] == ["2 of 30 companies have no prices"]
    assert report["warned"] == ["N03"]
    assert go(AT + 1, gone=NAMES[10:11])["problems"] == []


def test_nothing_is_recorded_after_the_open(go):
    jump(go.frames["N03"], AT, 0.15)
    sec = Sec()
    late = market_hours(DAYS[AT + 1])[0] - close(AT)
    report = go(AT, sec, hours=late.total_seconds() / 3600)
    assert report["missed_deadline"] and report["recorded"] == 0
    assert sec.asked == [] and not read(go)[0]


def test_run_needs_a_company_list(tmp_path):
    with pytest.raises(ValueError, match="No companies"):
        crowd.run(tmp_path, edgar=Sec())


class Listing(Sec):
    def __init__(self, count):
        moment = pd.Timestamp.now("UTC") - timedelta(days=30)
        super().__init__({f"C{i}": [moment] for i in range(count)})
        self.count = count

    def companies(self):
        return [{"cik_str": i, "ticker": f"C{i}"} for i in range(self.count)]

    def filings(self, cik, ticker, archive=True):
        return super().filings(cik, ticker, archive=False)


def test_repeat_shares_no_company_with_the_first_study(tmp_path):
    first, second = tmp_path / "1", tmp_path / "2"
    study.collect(Listing(30), first, count=8)
    study.collect(Listing(30), second, count=8, earlier=first / "companies.jsonl")
    lists = [
        {json.loads(x)["cik"] for x in (p / "companies.jsonl").read_text().splitlines()}
        for p in (first, second)
    ]
    assert lists[0] == set(range(0, 24, 3)) and len(lists[1]) == 8
    assert not lists[0] & lists[1]
    with pytest.raises(ValueError, match="No earlier companies"):
        study.collect(Listing(30), second, earlier=tmp_path / "none.jsonl")
