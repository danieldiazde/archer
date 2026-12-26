import csv
import json
import sys
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
import requests
from test_unseen import Missing

from archer.companies import surprises
from archer.data.daily import completed_sessions
from archer.events import bench

NOW = datetime(2026, 6, 16, 12, tzinfo=UTC)
# The second newest finished session, a Friday. The newest one is June 15.
LAST = date(2026, 6, 12)
DAYS = completed_sessions(date(2025, 1, 2), NOW)
WINDOW = [day for day in DAYS if day <= LAST][-21:]
# Three industries of twenty stocks each.
CODES = {"A": "2834", "B": "3571", "C": "4911"}
NAMES = [f"{letter}{i:02d}" for letter in CODES for i in range(20)]


def prices(seed, volume=1e6):
    moves = np.random.default_rng(seed).normal(0, 0.002, len(DAYS))
    close = 50 * np.exp(np.cumsum(moves))
    before = np.concatenate([[50.0], close[:-1]])
    frame = pd.DataFrame(
        {"Open": before, "Close": close, "Adj Close": close, "Volume": volume},
        index=pd.DatetimeIndex(DAYS),
    )
    return bounded(frame)


def bounded(frame):
    frame["High"] = frame[["Open", "Close"]].max(axis=1)
    frame["Low"] = frame[["Open", "Close"]].min(axis=1)
    return frame


def jump(frame, day, change, overnight=False):
    """A move during that session, or before its open."""
    frame = frame.copy()
    at = DAYS.index(day)
    for column in ("Open", "Close", "Adj Close"):
        start = at + (column == "Open" and not overnight)
        frame.iloc[start:, frame.columns.get_loc(column)] *= 1 + change
    return bounded(frame)


class Market:
    """Invented prices, their table, and the company pages."""

    def __init__(self, path, monkeypatch):
        self.frames = {name: prices(i) for i, name in enumerate(["SPY", *NAMES])}
        self.table = [
            {
                "ticker": name,
                "cik": i + 1,
                "name": f"{name} Inc",
                "sic": CODES[name[0]],
                "group": "large",
                "industry": f"Industry {name[0]}",
            }
            for i, name in enumerate(NAMES)
        ]
        self.pages, self.asked, self.sessions = {}, [], None
        self.path = path / "table.csv"
        monkeypatch.setattr(surprises, "download", self.download)
        monkeypatch.setattr(bench, "STOCKS_LEAST", 40)
        monkeypatch.setattr(bench, "PER_NUMBER", 5)

    def download(self, symbols, sessions):
        self.sessions = sessions
        wanted = pd.DatetimeIndex(sessions)
        return {
            s: self.frames[s].loc[self.frames[s].index.isin(wanted)]
            for s in symbols
            if s in self.frames
        }

    def add(self, ticker, **row):
        self.frames[ticker] = prices(len(self.frames), row.pop("volume", 1e6))
        base = {"ticker": ticker, "cik": len(self.table) + 1, "name": f"{ticker} Inc"}
        base |= {"sic": "2834", "group": "large", "industry": "Industry A"}
        self.table.append(base | row)

    def move(self, name, day, change, **how):
        self.frames[name] = jump(self.frames[name], day, change, **how)

    def about(self, cik):
        self.asked.append(cik)
        found = self.pages.get(cik, page())
        if isinstance(found, int):
            raise requests.HTTPError(str(found), response=Missing(found))
        return found

    def find(self):
        with self.path.open("w", newline="", encoding="utf8") as out:
            writer = csv.DictWriter(out, list(self.table[0]))
            writer.writeheader()
            writer.writerows(self.table)
        return surprises.find(self.path, edgar=self, clock=lambda: NOW)


@pytest.fixture
def market(tmp_path, monkeypatch):
    return Market(tmp_path, monkeypatch)


def page(*rows, older=False):
    """A company page. Each row is a form, its time and, for some, items."""
    recent = {
        "form": [r[0] for r in rows],
        "acceptanceDateTime": [r[1] for r in rows],
        "items": [r[2] if len(r) > 2 else "" for r in rows],
        "accessionNumber": [f"0000000001-26-{i:06d}" for i in range(len(rows))],
        "primaryDocument": [f"doc{i}.htm" for i in range(len(rows))],
    }
    files = [{"name": "older.json"}] if older else []
    return {"filings": {"recent": recent, "files": files}}


def of(result, ticker):
    return next(r for r in result["ups"] + result["downs"] if r["ticker"] == ticker)


def test_an_own_jump_is_found_and_a_shared_one_is_not(market, monkeypatch):
    monkeypatch.setattr(surprises, "EACH", 3)
    day = WINDOW[10]
    market.move("A05", day, 0.2)
    market.move("A06", day, -0.2)
    for i in range(20):
        market.move(f"B{i:02d}", day, 0.4)
    result = market.find()
    assert result["ups"][0]["ticker"] == "A05"
    assert result["downs"][0]["ticker"] == "A06"
    # Against the market the whole industry rose twice as much as the one stock.
    for row in result["ups"][1:] + result["downs"][1:]:
        assert abs(row["move"]) < 0.1
    top = result["ups"][0]
    assert 0.15 < top["move"] < 0.23
    assert top["cik"] == 6 and top["name"] == "A05 Inc"
    assert top["industry"] == "Industry A" and top["group"] == "large"
    assert top["biggest_day"] == str(day)
    assert top["biggest_day_move"] == pytest.approx(0.2, abs=0.02)
    assert top["note"] is None


def test_the_lists_hold_twenty_five_each(market):
    result = market.find()
    ups = [r["move"] for r in result["ups"]]
    downs = [r["move"] for r in result["downs"]]
    assert len(ups) == len(downs) == 25
    assert ups == sorted(ups, reverse=True) and downs == sorted(downs)
    assert min(ups) >= max(downs)
    assert result["companies"] == 60
    assert result["note"] == (
        "This list only gives ideas. A test must use other stocks or other years."
    )


def test_the_move_runs_from_the_first_open_to_the_last_close(market):
    first, last = WINDOW[0], WINDOW[-1]
    market.move("A01", first, 0.3)
    market.move("A02", last, 0.3)
    # Before the first open, and after the last day.
    market.move("A03", first, 0.3, overnight=True)
    market.move("A04", DAYS[-1], 0.3)
    result = market.find()
    assert (result["from"], result["to"]) == (str(first), str(last))
    assert of(result, "A01")["move"] > 0.25 and of(result, "A02")["move"] > 0.25
    assert of(result, "A01")["biggest_day"] == str(first)
    assert of(result, "A02")["biggest_day"] == str(last)
    for name in ("A03", "A04"):
        found = [r for r in result["ups"] + result["downs"] if r["ticker"] == name]
        assert all(abs(r["move"]) < 0.05 for r in found)
    assert market.sessions[-1] == LAST
    assert LAST - timedelta(days=430) <= market.sessions[0]
    assert market.sessions[0] < LAST - timedelta(days=425)


def test_the_biggest_day_follows_the_direction_of_the_whole_move(market):
    market.move("A01", WINDOW[3], 0.1)
    market.move("A01", WINDOW[8], -0.3)
    market.move("A02", WINDOW[3], -0.1)
    market.move("A02", WINDOW[8], 0.3)
    # A move before the first open is not part of the first day.
    market.move("A07", WINDOW[0], 0.4, overnight=True)
    market.move("A07", WINDOW[5], 0.2)
    result = market.find()
    assert of(result, "A01")["biggest_day"] == str(WINDOW[8])
    assert of(result, "A01")["biggest_day_move"] < -0.25
    assert of(result, "A02")["biggest_day"] == str(WINDOW[8])
    assert of(result, "A07")["biggest_day"] == str(WINDOW[5])


def test_the_biggest_day_is_measured_against_the_market(market):
    market.move("A01", WINDOW[3], 0.25)
    market.move("A01", WINDOW[8], 0.2)
    market.move("SPY", WINDOW[3], 0.15)
    result = market.find()
    assert of(result, "A01")["biggest_day"] == str(WINDOW[8])
    plain = of(result, "A01")["plain_move"]
    assert plain == pytest.approx(1.25 * 1.2 - 1.15, abs=0.03)


def test_funds_thin_stocks_and_the_market_never_appear(market):
    market.add("FUND", name="Gold ETF")
    market.add("THIN", volume=1e3)
    market.add("SPY2")
    market.table[-1] |= {"ticker": "SPY", "name": "SPDR S&P 500 ETF Trust"}
    for name in ("FUND", "THIN", "SPY"):
        market.move(name, WINDOW[10], 0.9)
    result = market.find()
    shown = {r["ticker"] for r in result["ups"] + result["downs"]}
    assert not shown & {"FUND", "THIN", "SPY"}
    assert result["companies"] == 60


def test_what_was_filed_up_to_the_close_of_the_biggest_day(market, monkeypatch):
    monkeypatch.setattr(surprises, "EACH", 1)
    day = WINDOW[10]
    since = WINDOW[0] - timedelta(days=90)
    market.move("A00", day, 0.3)
    market.move("A01", day, -0.3)

    def at(when, clock="14:00:00"):
        return f"{when}T{clock}.000Z"

    market.pages[1] = page(
        ("10-Q", at(since - timedelta(days=1))),
        ("10-K", at(since), "1.01"),
        ("4", at(since)),
        ("4", at(day)),
        ("4", at(since - timedelta(days=1))),
        ("4", at(day, "20:30:00")),
        ("424B2", at(day)),
        ("8-K", at(day, "20:00:00"), "2.02,9.01"),
        # The market closed at 20:00 UTC.
        ("8-K", at(day, "20:00:01"), "8.01"),
        ("SC 13D", at(day + timedelta(days=1))),
    )
    row = market.find()["ups"][0]
    assert [f["form"] for f in row["filings"]] == ["8-K", "10-K"]
    assert row["filings"][0] == {
        "form": "8-K",
        "accepted": at(day, "20:00:00"),
        "items": ["2.02", "9.01"],
        "url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000007/doc7.htm",
    }
    assert row["filings"][1]["items"] == []
    assert row["insider_reports"] == 2


def test_at_most_eight_filings_newest_first(market, monkeypatch):
    monkeypatch.setattr(surprises, "EACH", 1)
    market.move("A00", WINDOW[10], 0.3)
    days = WINDOW[:10]
    market.pages[1] = page(*[("8-K", f"{day}T14:00:00.000Z") for day in days])
    found = market.find()["ups"][0]["filings"]
    assert [f["accepted"][:10] for f in found] == [str(d) for d in days[:1:-1]]


@pytest.mark.parametrize(
    ("older", "oldest", "cut"),
    [(True, 89, True), (True, 90, False), (False, 89, False)],
)
def test_a_recent_list_that_is_too_short_is_named(
    market, monkeypatch, older, oldest, cut
):
    monkeypatch.setattr(surprises, "EACH", 1)
    market.move("A00", WINDOW[10], 0.3)
    when = f"{WINDOW[0] - timedelta(days=oldest)}T14:00:00.000Z"
    market.pages[1] = page(("8-K", when), older=older)
    note = market.find()["ups"][0]["note"]
    assert (note == "The recent list does not reach back far enough.") is cut


@pytest.mark.parametrize("bad", [500, {"name": "x"}])
def test_one_page_that_fails_leaves_the_others(market, bad):
    market.move("A00", WINDOW[10], 0.3)
    market.pages[1] = bad
    result = market.find()
    row = result["ups"][0]
    assert row["filings"] == [] and row["insider_reports"] is None
    assert row["note"].startswith("The company page failed")
    assert len(market.asked) == 50
    assert sum(r["note"] is not None for r in result["ups"] + result["downs"]) == 1


def test_five_failed_pages_in_a_row_stop_the_run(market):
    market.pages = dict.fromkeys(range(1, 61), 500)
    with pytest.raises(RuntimeError, match="does not answer"):
        market.find()
    assert len(market.asked) == 5


@pytest.mark.parametrize("status", [404, 500])
def test_missing_pages_and_scattered_failures_do_not_stop_it(market, status):
    order = [r["cik"] for side in ("ups", "downs") for r in market.find()[side]]
    # All fifty are missing pages, or four in five fail, never five in a row.
    bad = order if status == 404 else [c for i, c in enumerate(order) if i % 5 != 4]
    market.pages = dict.fromkeys(bad, status)
    assert len(market.find()["downs"]) == 25


def test_a_failed_download_is_refused(market):
    for name in NAMES[:6]:
        del market.frames[name]
    assert market.find()["companies"] == 54
    blank = market.frames[NAMES[6]] * np.nan
    market.frames[NAMES[6]] = blank
    with pytest.raises(ValueError, match="7 companies have no prices"):
        market.find()


def test_a_download_without_the_market_is_refused(market):
    del market.frames["SPY"]
    with pytest.raises(ValueError, match="download failed"):
        market.find()


def test_too_few_stocks_to_compare_is_an_error(market, monkeypatch):
    monkeypatch.setattr(bench, "STOCKS_LEAST", 61)
    with pytest.raises(ValueError, match="Too few stocks"):
        market.find()


def test_the_command_writes_the_file(tmp_path, monkeypatch, capsys):
    report = {"companies": 2, "from": "a", "to": "b", "ups": [], "downs": []}
    seen = []
    monkeypatch.setenv("SEC_CONTACT", "a@b.c")
    monkeypatch.setattr(surprises, "find", lambda t, **k: seen.append(t) or report)
    out = tmp_path / "out.json"
    monkeypatch.setattr(sys, "argv", ["surprises", "table.csv", str(out)])
    surprises.main()
    assert json.loads(out.read_text()) == report
    assert str(seen[0]) == "table.csv"
    assert "2 companies compared" in capsys.readouterr().out
