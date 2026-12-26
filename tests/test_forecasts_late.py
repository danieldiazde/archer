"""The nightly log of late reports, from the SEC's list to scored cases, all invented."""

import json
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
import requests
from test_crowd import DAYS, INDEX, PRICES, close, prices

from archer.data.daily import fill_last_close
from archer.forecasts import __main__ as command
from archer.forecasts import late
from archer.forecasts.log import (
    Forecast,
    ForecastLog,
    Outcome,
    Question,
    Recorded,
)
from archer.sessions import advance, market_hours

AT = 600
DAY = DAYS[AT]
END = AT + 63
# The first session at which the 63 sessions can be settled, and at which a stock
# without a price at the end counts as gone.
DUE, GONE = END + 1, END + 5
NAMES = [f"S{i:03d}" for i in range(230)]
CIKS = {name: 1000 + i for i, name in enumerate(NAMES)}
SIC = {name: "3571" if i % 2 else "6021" for i, name in enumerate(NAMES)}
CALM = 0.002


@pytest.fixture(scope="module")
def market():
    return {"SPY": prices(1, 0.0005)} | {
        n: prices(10 + i, CALM) for i, n in enumerate(NAMES)
    }


def stamp(at):
    return str(DAYS[at])


class Sec:
    """A small SEC: a quarterly index, a ticker list and company pages."""

    def __init__(self):
        self.filed, self.about_broken, self.closed = [], set(), {}
        self.tickers = {cik: name for name, cik in CIKS.items()}
        self.pages, self.asked, self.down = {}, [], False
        self.through = DAYS[-1]

    def notice(self, ticker, filed, form="NT 10-K", accession=None, cik=None):
        cik = CIKS[ticker] if cik is None else cik
        accession = accession or f"{ticker}-{filed}"
        self.filed.append((cik, form, str(filed), accession))

    def _get(self, url):
        year, quarter = url.split("/")[-3], int(url.split("/")[-2][-1])
        self.asked.append((int(year), quarter))
        if code := self.closed.get((int(year), quarter)):
            response = type("R", (), {"status_code": code})()
            raise requests.HTTPError(response=response)
        daily = [(1, "8-K", str(d), f"k-{d}") for d in DAYS if d <= self.through]
        lines = [
            f"{cik}|N|{form}|{filed}|edgar/data/{cik}/{accession}.txt"
            for cik, form, filed, accession in daily + self.filed
            if filed.startswith(year) and (int(filed[5:7]) + 2) // 3 == quarter
        ]
        return type("R", (), {"content": "\n".join(lines).encode()})

    def companies(self):
        if self.down:
            raise requests.ConnectionError
        return [{"cik_str": c, "ticker": t} for c, t in self.tickers.items()]

    def about(self, cik):
        if cik in self.about_broken:
            raise requests.ConnectionError
        found = self.tickers[cik]
        return self.pages.get(cik) or {"name": f"{found} Inc", "sic": SIC.get(found)}


class World:
    def __init__(self, root, frames, monkeypatch):
        self.root, self.sec = root, Sec()
        self.frames = {n: f.copy() for n, f in frames.items()}
        self.gone, self.blank, self.downloads = set(), set(), []
        self.table = self.write_table(DAY, NAMES)
        monkeypatch.setattr(late, "download", self.feed)
        monkeypatch.setattr(late, "fill_last_close", self.fill)

    def write_table(self, day, names):
        path = self.root / f"table-{day}.csv"
        rows = {"ticker": names, "name": names, "sic": [SIC.get(n, "") for n in names]}
        self.root.mkdir(exist_ok=True)
        pd.DataFrame(rows).to_csv(path, index=False)
        return path

    def feed(self, symbols, sessions):
        # Nothing after the decision may be asked for.
        assert market_hours(sessions[-1])[1] <= self.now
        self.downloads.append((list(symbols), sessions[0], sessions[-1]))
        first, last = str(sessions[0]), str(sessions[-1])
        found = {}
        for name in symbols:
            if name in self.gone:
                continue
            frame = self.frames[name].loc[first:last].copy()
            frame[["Dividends", "Stock Splits"]] = 0.0
            if name in self.blank:
                frame.loc[frame.index[-1], ["Close", "Adj Close"]] = np.nan
            found[name] = frame
        return found

    def fill(self, frames, sessions):
        def quote(symbol):
            raise LookupError(symbol)

        return fill_last_close(frames, sessions, quote)

    def record(self, at=AT, moment=None):
        self.now = moment or close(at) + timedelta(hours=2)
        return late.record(self.root, edgar=self.sec, clock=lambda: self.now)

    def follow(self, at, tables=None):
        self.now = close(at) + timedelta(hours=2)
        tables = {DAY: self.table} if tables is None else tables
        return late.follow(self.root, tables=tables, clock=lambda: self.now)

    def log(self):
        return ForecastLog(self.root / "forecasts.sqlite")

    def cases(self):
        return {f.body.question.asset: f.body for f in self.log().read()[0]}

    def results(self):
        return {o.body.question.asset: o.body.value for o in self.log().read()[1]}

    def lines(self, name):
        path = self.root / name
        if not path.is_file():
            return []
        return [json.loads(x) for x in path.read_text().splitlines()]


@pytest.fixture
def world(tmp_path, market, monkeypatch):
    return World(tmp_path / "state", market, monkeypatch)


def gain(frame, end, at=AT):
    """From the next open to a close."""
    return frame["Close"].iloc[end] / frame["Open"].iloc[at + 1] - 1


def excess(world, name, end, market_end=END):
    return gain(world.frames[name], end) - gain(world.frames["SPY"], market_end)


def test_a_new_notice_is_locked_with_everything_needed_later(world):
    world.sec.notice("S000", DAY, "NT 10-Q")
    report = world.record()
    assert report["recorded"] == ["S000"] and report["problems"] == []
    assert report["index_through"] == str(DAY) == report["session"]
    assert report["next_open"] == market_hours(DAYS[AT + 1])[0].isoformat()
    assert report["notices"] == 1 and not report["missed_deadline"]
    case = world.cases()["S000"]
    assert case.question == Question(
        asset="S000", target="similar", horizon=63, as_of=DAY
    )
    assert (case.arm, case.version, case.value) == ("late_notice", "1", -0.03)
    assert case.evidence == (
        f"S000-{DAY}",
        "form:NT 10-Q",
        f"filed:{DAY}",
        "cik:1000",
        "sic:6021",
    )
    before = world.frames["S000"].iloc[AT - 63 : AT]
    expected = (before["Close"] * before["Volume"]).median()
    assert case.features == {"dollars": pytest.approx(expected), "waited": 0.0}
    saved = pd.read_csv(world.root / "history" / f"{DAY}-S000.csv", index_col=0)
    assert saved.index[-1] == str(DAY)
    assert date.fromisoformat(saved.index[0]) >= DAY - timedelta(days=400)
    assert date.fromisoformat(saved.index[0]) < DAY - timedelta(days=395)


def test_a_second_run_in_one_night_changes_nothing(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.downloads.clear()
    again = world.record()
    assert again["recorded"] == [] and again["left"] == {}
    assert len(world.log().read()[0]) == len(world.lines("notices.jsonl")) == 1
    assert world.downloads == []


@pytest.mark.parametrize(("late_by", "kept"), [(0, True), (1, True), (5, True), (6, 0)])
def test_a_notice_stays_news_for_five_sessions(world, late_by, kept):
    world.sec.notice("S000", DAY)
    report = world.record(AT + late_by)
    assert (report["recorded"] == ["S000"]) == bool(kept)
    if kept:
        case = world.cases()["S000"]
        assert case.features["waited"] == late_by
        assert case.question.as_of == DAYS[AT + late_by]
    assert world.lines("left.jsonl") == []


def test_friday_and_weekend_filings_are_bought_on_monday(world):
    at = next(i for i in range(AT, AT + 9) if DAYS[i].weekday() == 4)
    saturday = DAYS[at] + timedelta(days=1)
    world.sec.notice("S000", DAYS[at])
    world.sec.notice("S001", saturday)
    # Friday night: Saturday's filing does not exist yet.
    assert world.record(at)["recorded"] == ["S000"]
    night = close(at) + timedelta(days=1)
    assert world.record(moment=night)["recorded"] == ["S001"]
    assert world.cases()["S001"].question.as_of == DAYS[at]
    assert world.cases()["S001"].features["waited"] == 0


def test_a_filing_of_a_day_that_has_not_closed_waits(world):
    world.sec.notice("S000", DAY)
    early = market_hours(DAY)[1] - timedelta(hours=1)
    report = world.record(moment=early)
    assert report["session"] == stamp(AT - 1) and report["missed_deadline"]
    assert world.cases() == {}
    before_open = market_hours(DAY)[0] - timedelta(hours=1)
    report = world.record(moment=before_open)
    assert not report["missed_deadline"] and report["recorded"] == []
    assert report["waiting"] == [] and world.lines("left.jsonl") == []
    assert world.record()["recorded"] == ["S000"]


def test_nothing_is_locked_from_the_next_open_on(world):
    world.sec.notice("S000", DAY)
    world.sec.notice("S001", DAY, cik=5)
    opens = market_hours(DAYS[AT + 1])[0]
    report = world.record(moment=opens)
    assert report["missed_deadline"] and report["recorded"] == []
    assert world.cases() == {} and report["notices"] == 2
    # Nothing is decided either, so the next night can do it.
    assert report["left"] == {} and world.downloads == []
    assert world.record(moment=opens - timedelta(seconds=1))["recorded"] == ["S000"]


def test_a_run_that_takes_until_the_open_locks_nothing(world, monkeypatch):
    world.sec.notice("S000", DAY)
    feed = world.feed

    def slow(symbols, sessions):
        found = feed(symbols, sessions)
        world.now = market_hours(DAYS[AT + 1])[0]
        return found

    monkeypatch.setattr(late, "download", slow)
    report = world.record()
    assert report["missed_deadline"] and report["recorded"] == []
    assert world.cases() == {}


@pytest.mark.parametrize(("days", "kept"), [(200, False), (365, False), (366, True)])
def test_only_the_first_notice_in_a_year_counts(world, days, kept):
    world.sec.notice("S000", DAY - timedelta(days=days))
    world.sec.notice("S000", DAY)
    assert (world.record()["recorded"] == ["S000"]) == kept


def test_an_ignored_notice_still_counts_as_the_previous_one(world):
    for days in (390, 200, 0):
        world.sec.notice("S000", DAY - timedelta(days=days))
    assert world.record()["recorded"] == []
    assert len(world.lines("notices.jsonl")) == 3


def test_an_entry_that_arrives_late_logs_no_company_twice(world):
    world.sec.notice("S000", DAY, accession="b")
    world.record()
    world.sec.notice("S000", DAY, accession="a")
    world.sec.notice("S000", DAYS[AT - 1], accession="c")
    for at in (AT, AT + 1):
        assert world.record(at)["recorded"] == []
    assert len(world.log().read()[0]) == 1
    # Also for a company that was left out.
    world.sec.notice("S001", DAY, accession="z", cik=5)
    assert world.record()["left"] == {"5": "no ticker"}
    world.sec.notice("S001", DAY, accession="y", cik=5)
    assert world.record()["left"] == {}


def test_companies_that_file_together_are_decided_one_by_one(world):
    world.sec.notice("S000", DAY, accession="joint", cik=5)
    world.sec.notice("S000", DAY, accession="joint")
    report = world.record()
    assert report["recorded"] == ["S000"] and report["left"] == {"5": "no ticker"}
    assert world.record()["left"] == {} and len(world.lines("left.jsonl")) == 1


def test_two_companies_with_one_ticker(world):
    world.sec.tickers[9001] = "S000"
    world.sec.notice("S000", DAY, accession="a", cik=9001)
    world.sec.notice("S000", DAY, accession="b")
    world.sec.notice("S005", DAY)
    report = world.record()
    assert sorted(report["recorded"]) == ["S000", "S005"]
    assert report["left"] == {"9001": "another company has this ticker"}
    assert world.cases()["S000"].evidence[3] == "cik:1000"


def test_a_ticker_that_moved_on_the_same_night(world):
    world.sec.notice("S000", DAY)
    world.record()
    del world.sec.tickers[CIKS["S000"]]
    world.sec.tickers[9001] = "S000"
    world.sec.notice("S000", DAY, accession="new", cik=9001)
    world.sec.notice("S005", DAY)
    report = world.record()
    assert report["recorded"] == ["S005"]
    assert report["left"] == {"9001": "another company has this ticker"}


def test_every_notice_since_the_log_began_is_accounted_for(world):
    world.sec.notice("S000", DAYS[AT - 8])
    assert world.record()["left"] == {}
    assert json.loads((world.root / "start.json").read_text()) == {"began": str(DAY)}
    # Filed on the first day but not yet in the list, then eight nights without a run.
    world.sec.notice("S001", DAY)
    world.sec.notice("S002", DAYS[AT - 1])
    world.sec.notice("S003", DAYS[AT + 1])
    report = world.record(AT + 8)
    late_one = "seen too late"
    assert report["left"] == {str(CIKS["S001"]): late_one, str(CIKS["S003"]): late_one}
    assert world.lines("left.jsonl")[0]["ticker"] is None
    assert world.record(AT + 9)["left"] == {}


def test_every_reason_to_leave_out_is_final(world):
    world.sec.notice("S000", DAY, cik=5)
    world.sec.notice("S001", DAY)
    world.sec.pages[CIKS["S001"]] = {"name": "Gold ETF", "sic": "6221"}
    world.sec.notice("S002", DAY)
    world.frames["S002"]["Volume"] = 1_000.0
    world.sec.notice("S003", DAY)
    world.frames["S003"].loc[INDEX[: AT - 40], PRICES] = np.nan
    report = world.record()
    thin = "trades too little or short history"
    assert report["left"] == {"5": "no ticker", "S001": "fund", "S002": thin} | {
        "S003": thin
    }
    assert report["recorded"] == report["waiting"] == report["problems"] == []
    first = world.lines("left.jsonl")[0]
    assert first == {
        "accession": f"S000-{DAY}",
        "cik": 5,
        "filed": str(DAY),
        "ticker": None,
        "reason": "no ticker",
    }
    assert world.lines("left.jsonl")[1]["ticker"] == "S001"
    world.downloads.clear()
    assert world.record()["left"] == {} and world.downloads == []


SEC_DOWN, BLANK = "the SEC did not answer", "recent prices are incomplete"


@pytest.mark.parametrize(
    ("trouble", "reason"),
    [
        ("about", SEC_DOWN),
        ("companies", SEC_DOWN),
        ("prices", "no prices"),
        ("blank", "no prices"),
        ("close", BLANK),
        ("volume", BLANK),
        ("fifth", BLANK),
        ("market", "no market prices"),
        ("hole", "no market prices"),
    ],
)
def test_what_cannot_be_decided_is_tried_again_and_given_up(world, trouble, reason):
    world.sec.notice("S000", DAY)
    if trouble == "about":
        world.sec.about_broken.add(CIKS["S000"])
    elif trouble == "companies":
        world.sec.down = True
    elif trouble == "prices":
        world.gone.add("S000")
    elif trouble == "blank":
        world.frames["S000"].loc[:, [*PRICES, "Volume"]] = np.nan
    elif trouble == "close":
        world.blank.add("S000")
    elif trouble == "volume":
        world.frames["S000"].loc[INDEX[AT:], "Volume"] = np.nan
    elif trouble == "fifth":
        # Blank until the last try, which is five sessions later.
        world.frames["S000"].loc[INDEX[[AT - 4, AT + 1]], "Close"] = np.nan
    elif trouble == "market":
        world.gone.add("SPY")
    else:
        world.frames["SPY"].loc[INDEX[AT - 30], "Close"] = np.nan
    said = {"no prices": [], BLANK: [], "no market prices": ["No market prices."]}
    label = str(CIKS["S000"]) if trouble == "companies" else "S000"
    for at in (AT, AT + 5):
        report = world.record(at)
        assert report["waiting"] == [label] and report["left"] == {}
        assert report["problems"] == said.get(reason, [f"{label}: {reason}"])
        assert world.lines("left.jsonl") == [] and world.cases() == {}
    report = world.record(AT + 6)
    assert report["left"] == {label: reason} and report["waiting"] == []
    assert world.lines("left.jsonl")[0]["reason"] == reason
    assert world.record(AT + 7)["left"] == {}


def test_a_blank_close_the_day_before_is_waited_for(world):
    world.sec.notice("S000", DAY)
    whole = world.frames["S000"].copy()
    world.frames["S000"].loc[INDEX[AT - 1], ["Close", "Adj Close"]] = np.nan
    report = world.record()
    assert report["waiting"] == ["S000"] and report["left"] == {}
    world.frames["S000"] = whole
    assert world.record(AT + 1)["recorded"] == ["S000"]


def test_a_blank_older_than_five_sessions_is_not_waited_for(world):
    world.sec.notice("S000", DAY)
    world.frames["S000"].loc[INDEX[AT - 5], "Close"] = np.nan
    assert world.record()["left"] == {"S000": "trades too little or short history"}


def test_no_trade_on_the_day_itself_counts(world):
    world.sec.notice("S000", DAY)
    world.frames["S000"].loc[INDEX[AT], "Volume"] = 0.0
    assert world.record()["left"] == {"S000": "trades too little or short history"}


@pytest.mark.parametrize(
    ("notices", "missing", "failed"),
    [(2, 2, False), (3, 2, False), (3, 3, True), (5, 3, True), (6, 3, False)],
)
def test_many_new_stocks_without_prices_are_a_failure(world, notices, missing, failed):
    for name in NAMES[:notices]:
        world.sec.notice(name, DAY)
    world.gone.update(NAMES[: missing - 1])
    world.blank.add(NAMES[missing - 1])
    report = world.record()
    assert len(report["waiting"]) == missing
    said = [f"{missing} of {notices} new stocks have no prices"] if failed else []
    assert report["problems"] == said


def test_a_later_try_succeeds(world):
    world.sec.notice("S000", DAY)
    world.blank.add("S000")
    world.record()
    world.blank.clear()
    report = world.record(AT + 1)
    assert report["recorded"] == ["S000"] and report["problems"] == []
    assert world.record(AT + 9)["left"] == {}


def test_a_blank_close_is_filled_from_the_closing_quote(world, monkeypatch):
    truth = float(world.frames["S000"]["Close"].iloc[AT])
    spy = float(world.frames["SPY"]["Close"].iloc[AT])

    def fill(frames, sessions):
        def quote(symbol):
            return {"S000": truth, "SPY": spy}[symbol], close(AT)

        return fill_last_close(frames, sessions, quote)

    monkeypatch.setattr(late, "fill_last_close", fill)
    world.blank.update(["S000", "SPY"])
    world.sec.notice("S000", DAY)
    assert world.record()["recorded"] == ["S000"]
    saved = pd.read_csv(world.root / "history" / f"{DAY}-S000.csv", index_col=0)
    assert saved["Close"].iloc[-1] == pytest.approx(truth)


def test_a_run_that_died_halfway_is_repeated(world, monkeypatch):
    world.sec.notice("S000", DAY)

    def die(symbols, sessions):
        raise RuntimeError("power cut")

    monkeypatch.setattr(late, "download", die)
    with pytest.raises(RuntimeError):
        world.record()
    monkeypatch.setattr(late, "download", world.feed)
    assert world.record()["recorded"] == ["S000"]
    assert len(world.lines("notices.jsonl")) == 1


def test_later_scans_start_ten_days_before_the_newest_notice(world):
    world.sec.notice("S000", DAY)
    world.record()
    assert len(set(world.sec.asked)) >= 5
    world.sec.asked.clear()
    world.sec.notice("S001", DAY - timedelta(days=10))
    world.sec.notice("S002", DAY - timedelta(days=11))
    assert world.record()["notices"] == 2
    assert len(world.sec.asked) <= 2


def first_of_quarter():
    return next(
        i
        for i in range(AT, len(DAYS))
        if DAYS[i].month % 3 == 1 != DAYS[i - 1].month % 3
    )


@pytest.mark.parametrize("code", [403, 404])
def test_the_newest_quarter_can_be_missing_in_its_first_days(world, code):
    at = first_of_quarter()
    day = DAYS[at]
    world.sec.closed[day.year, (day.month + 2) // 3] = code
    world.sec.notice("S000", DAYS[at - 1])
    report = world.record(at)
    assert report["recorded"] == ["S000"]
    assert report["problems"] == [f"The SEC's list ends on {DAYS[at - 1]}"]


@pytest.mark.parametrize(("quarters_back", "code"), [(1, 404), (0, 500)])
def test_other_failures_of_the_list_are_reported(world, quarters_back, code):
    at = first_of_quarter()
    day = DAYS[at - quarters_back]
    world.sec.closed[day.year, (day.month + 2) // 3] = code
    world.sec.notice("S000", DAYS[at - 1])
    report = world.record(at)
    assert report["problems"] == ["The SEC's list could not be read: HTTPError"]
    assert report["index_through"] is None and report["notices"] == 0


def test_a_list_that_stops_early_is_noted_and_used(world):
    world.sec.through = DAYS[AT - 1]
    world.sec.notice("S000", DAYS[AT - 1])
    report = world.record()
    assert report["recorded"] == ["S000"]
    assert report["problems"] == [f"The SEC's list ends on {DAYS[AT - 1]}"]


def by_hand(world, names, case="S000"):
    """The comparison again, stock by stock and with its own regression."""
    market = world.frames["SPY"]
    rows = {}
    for name in names:
        frame = world.frames[name]
        price = np.log(frame["Adj Close"])
        dollars = frame["Close"] * frame["Volume"]
        rows[name] = [
            price.iloc[AT - 21] - price.iloc[AT - 252],
            price.iloc[AT] - price.iloc[AT - 21],
            np.std(np.diff(price.iloc[AT - 63 : AT + 1]), ddof=1),
            dollars.iloc[AT - 63 : AT].median(),
            gain(frame, END) - gain(market, END),
        ]
    table = pd.DataFrame(
        rows, index=["year", "month", "risk", "dollars", "value"]
    ).T.sort_index()
    places = (table.iloc[:, :4].rank() - 1) / (len(table) - 1) - 0.5
    industry = pd.get_dummies(pd.Series(SIC)[table.index]).astype(float)
    design = np.column_stack([industry, places])
    weights = np.linalg.pinv(design) @ table["value"].to_numpy()
    left = table["value"] - design @ weights
    return left[case] - left.drop(case).mean()


def test_a_case_is_compared_with_similar_stocks(world):
    world.sec.notice("S000", DAY)
    world.record()
    assert world.follow(END)["settled"] == {}
    report = world.follow(DUE)
    expected = by_hand(world, NAMES)
    assert report["settled"] == {"S000": pytest.approx(expected, abs=1e-9)}
    assert world.results()["S000"] == report["settled"]["S000"]
    assert report["open"] == 0 and report["problems"] == report["unsettled"] == []
    assert report["so_far"] == {} and report["from_last_note"] == []
    world.downloads.clear()
    assert world.follow(DUE + 1)["open"] == 0 and world.downloads == []


def test_a_falling_stock_among_falling_stocks_shows_no_loss(world):
    fall = np.exp(-0.3 * np.clip((np.arange(len(DAYS)) - AT) / 63, 0, 1))
    for name in NAMES[::2]:
        world.frames[name][PRICES] = world.frames[name][PRICES].mul(fall, axis=0)
    world.sec.notice("S000", DAY)
    world.record()
    value = world.follow(DUE)["settled"]["S000"]
    assert gain(world.frames["S000"], END) - gain(world.frames["SPY"], END) < -0.2
    assert abs(value) < 0.05


def test_the_table_from_before_the_case_is_used(world, market):
    world.sec.notice("S000", DAY)
    world.record()
    later = world.write_table(DAYS[AT + 30], NAMES[:215])
    report = world.follow(DUE, {DAYS[AT + 30]: later, DAY: world.table})
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=1e-9)
    assert by_hand(world, NAMES) != pytest.approx(by_hand(world, NAMES[:215]), abs=1e-9)


def test_which_table_serves_a_case():
    days = [DAYS[10], DAYS[20], DAYS[30]]
    assert late._table_day(days, DAYS[20]) == DAYS[20]
    assert late._table_day(days, DAYS[29]) == DAYS[20]
    assert late._table_day(days, DAYS[99]) == DAYS[30]
    assert late._table_day(days, DAYS[5]) == DAYS[10]


def test_later_prices_change_nothing(world):
    world.sec.notice("S000", DAY)
    world.record()
    for name in ["SPY", *NAMES[::3]]:
        world.frames[name].loc[INDEX[END + 1] :, PRICES] *= 0.5
    report = world.follow(END + 20)
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=1e-9)
    assert world.downloads[-1][2] == DAYS[END]
    assert world.downloads[-1][1] >= DAY - timedelta(days=400)


def test_the_case_stock_is_compared_from_its_saved_history(world):
    world.sec.notice("S000", DAY)
    world.record()
    expected = by_hand(world, NAMES)
    world.follow(END)
    # The source rewrites the past of a stock that is in trouble.
    world.frames["S000"].loc[: INDEX[AT - 30], PRICES] *= 1.5
    assert world.follow(DUE)["settled"]["S000"] == pytest.approx(expected, abs=1e-9)


def test_a_ticker_that_reads_like_a_blank_and_one_outside_the_table(world, market):
    world.frames["NA"] = world.frames["S000"].copy()
    SIC["NA"] = "6021"
    try:
        world.sec.tickers[CIKS["S000"]] = "NA"
        world.sec.notice("S000", DAY)
        world.record()
        table = world.write_table(DAY, ["NA", *NAMES[1:]])
        assert "NA" in world.follow(DUE, {DAY: table})["settled"]
        assert "NA" in world.downloads[-1][0]
    finally:
        del SIC["NA"]


def test_a_stock_that_left_the_table_is_still_compared(world):
    world.sec.notice("S000", DAY)
    world.record()
    table = world.write_table(DAY, NAMES[1:])
    report = world.follow(DUE, {DAY: table})
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=1e-9)


def test_cases_of_different_days_do_not_disturb_each_other(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.sec.notice("S001", DAYS[AT + 3])
    world.record(AT + 3)
    report = world.follow(END + 4)
    assert set(report["settled"]) == {"S000", "S001"}
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=1e-9)


def test_notes_and_results_so_far(world):
    world.sec.notice("S000", DAY)
    world.record()
    assert world.follow(AT)["so_far"] == {}
    report = world.follow(AT + 20)
    own, index = gain(world.frames["S000"], AT + 20), gain(world.frames["SPY"], AT + 20)
    assert report["so_far"] == {
        "S000": [
            str(DAY),
            stamp(AT + 20),
            pytest.approx(own),
            pytest.approx(index),
        ]
    }
    assert report["open"] == 1 and report["unsettled"] == []
    assert world.downloads[-1][0] == ["SPY", "S000"]
    saved = json.loads((world.root / "notes.json").read_text())
    assert saved == {f"{DAY} S000": [stamp(AT + 20), pytest.approx(own)]}


def test_a_stock_that_disappears_keeps_its_last_note(world):
    world.sec.notice("S000", DAY)
    world.record()
    # The market jumps after the stock is gone. Cash misses that.
    world.frames["SPY"].loc[INDEX[AT + 30] :, PRICES] *= 1.1
    world.follow(AT + 10)
    world.follow(AT + 20)
    world.gone.add("S000")
    for at in (DUE, GONE - 1):
        report = world.follow(at)
        assert report["settled"] == {} and report["unsettled"] == ["S000"]
        assert report["open"] == 1
    report = world.follow(GONE)
    assert report["from_last_note"] == ["S000"] and report["open"] == 0
    # The money waits in cash while the market goes on to the end.
    left = excess(world, "S000", AT + 20)
    others = by_hand(world, NAMES) - (excess(world, "S000", END))
    # Its own gap moves the fitted numbers a little.
    assert report["settled"]["S000"] == pytest.approx(left + others, abs=0.005)


def test_a_changed_ticker_is_followed(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.frames["NEWT"] = world.frames["S000"]
    world.gone.add("S000")
    world.sec.tickers[CIKS["S000"]] = "NEWT"
    world.record(AT + 10)
    saved = json.loads((world.root / "tickers.json").read_text())
    assert saved == {f"{DAY} S000": "NEWT"}
    report = world.follow(DUE)
    assert report["from_last_note"] == []
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=0.002)
    assert world.downloads[-2][0] == ["SPY", "NEWT", "S000"]


@pytest.mark.parametrize(("listed", "ticker"), [(False, "S000"), (True, None)])
def test_a_company_that_left_the_list(world, listed, ticker):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 20)
    del world.sec.tickers[CIKS["S000"]]
    if listed:
        world.sec.tickers[9001] = "S000"
        # The new owner of the ticker has its own prices.
        world.frames["S000"] = world.frames["S005"] * 1.0
    # Also on a night that is too late to decide anything.
    world.record(moment=market_hours(DAYS[AT + 31])[0])
    saved = json.loads((world.root / "tickers.json").read_text())
    assert saved == {f"{DAY} S000": ticker}
    if listed:
        world.follow(DUE)
        report = world.follow(GONE)
        assert report["from_last_note"] == ["S000"]
        assert world.downloads[-2][0] == ["SPY", "S000"]


def test_another_security_of_the_company_is_not_followed(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 10)
    # The company's warrants come first on the SEC's list one day.
    world.frames["S000W"] = prices(777, 0.03)
    world.sec.tickers[CIKS["S000"]] = "S000W"
    world.record(AT + 20)
    world.follow(AT + 40)
    saved = json.loads((world.root / "notes.json").read_text())[f"{DAY} S000"]
    assert saved == [stamp(AT + 40), pytest.approx(gain(world.frames["S000"], AT + 40))]
    report = world.follow(DUE)
    assert report["from_last_note"] == []
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=0.002)


def test_a_share_that_goes_on_under_a_new_company_number(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 10)
    # A new parent takes over the ticker, and the stock halves later.
    del world.sec.tickers[CIKS["S000"]]
    world.sec.tickers[9001] = "S000"
    world.frames["S000"].loc[INDEX[AT + 20] :, PRICES] *= 0.5
    world.record(AT + 30)
    report = world.follow(DUE)
    assert report["from_last_note"] == []
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=0.002)
    assert report["settled"]["S000"] < -0.4


@pytest.mark.parametrize(("off", "same"), [(0.004, True), (0.006, False)])
def test_how_closely_a_changed_ticker_must_give_the_noted_price(world, off, same):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 10)
    world.frames["NEWT"] = world.frames["S000"].copy()
    world.frames["NEWT"].loc[INDEX[AT + 10] :, PRICES] *= 1 + off
    world.gone.add("S000")
    world.sec.tickers[CIKS["S000"]] = "NEWT"
    world.record(AT + 20)
    world.follow(AT + 30)
    saved = json.loads((world.root / "notes.json").read_text())[f"{DAY} S000"]
    assert saved[0] == stamp(AT + 30 if same else AT + 10)


def test_an_unread_ticker_list_keeps_the_old_one(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.sec.down = True
    report = world.record(AT + 1)
    assert report["problems"] == [
        "The SEC's ticker list could not be read: ConnectionError"
    ]
    saved = json.loads((world.root / "tickers.json").read_text())
    assert saved == {f"{DAY} S000": "S000"}


def test_one_empty_answer_after_an_outage_settles_nothing(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 20)
    world.gone.add("S000")
    for _ in range(2):
        assert world.follow(GONE)["settled"] == {}
    world.gone.clear()
    # A price in between wipes the earlier miss.
    world.follow(GONE + 1, {})
    world.gone.add("S000")
    assert world.follow(GONE + 2)["settled"] == {}
    assert world.follow(GONE + 3)["from_last_note"] == ["S000"]


def test_an_older_note_never_replaces_a_newer_one(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.frames["SPY"].loc[INDEX[AT + 15] :, PRICES] *= 1.1
    world.follow(AT + 20)
    world.frames["S000"].loc[INDEX[AT + 11] :, PRICES] = np.nan
    report = world.follow(AT + 30)
    assert report["so_far"]["S000"][1:] == [
        stamp(AT + 20),
        pytest.approx(gain(world.frames["S000"].ffill(), AT + 10), abs=0.1),
        pytest.approx(gain(world.frames["SPY"], AT + 20)),
    ]
    assert json.loads((world.root / "notes.json").read_text())[f"{DAY} S000"][0] == (
        stamp(AT + 20)
    )


def test_a_frame_full_of_blanks_is_no_price(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 20)
    whole = {n: world.frames[n].copy() for n in NAMES[-24:]}
    for name in whole:
        world.frames[name].loc[:, [*PRICES, "Volume"]] = np.nan
    report = world.follow(DUE)
    assert report["problems"] == [
        f"24 of 230 companies in {world.table.name} have no prices"
    ]
    world.frames |= whole
    world.frames["S000"].loc[:, [*PRICES, "Volume"]] = np.nan
    world.follow(GONE)
    assert world.follow(GONE + 1)["from_last_note"] == ["S000"]


def test_a_halt_in_the_middle_changes_nothing(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.frames["S000"].loc[INDEX[AT + 30], PRICES] = np.nan
    report = world.follow(DUE)
    assert report["from_last_note"] == []
    assert report["settled"]["S000"] == pytest.approx(by_hand(world, NAMES), abs=1e-9)


def test_a_broken_price_ends_the_result_the_day_before(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.frames["S000"].loc[INDEX[AT + 40] :, PRICES] *= 5
    assert world.follow(GONE - 1)["unsettled"] == ["S000"]
    report = world.follow(GONE)
    assert report["from_last_note"] == ["S000"]
    note = json.loads((world.root / "notes.json").read_text())[f"{DAY} S000"]
    assert note == [stamp(AT + 39), pytest.approx(gain(world.frames["S000"], AT + 39))]
    assert report["settled"]["S000"] < 0.1


def test_a_stock_that_never_traded_is_lost_after_sixty_sessions(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.frames["S000"].loc[INDEX[AT + 1], PRICES] = np.nan
    for at in (GONE, END + 59):
        report = world.follow(at)
        assert report["unsettled"] == ["S000"] and report["lost"] == []
        assert report["open"] == 1 and report["so_far"] == {}
    report = world.follow(END + 60)
    assert report["lost"] == ["S000"] and report["open"] == 0
    assert report["unsettled"] == [] and report["settled"] == {}


def test_a_lost_first_price_waits_sixty_sessions(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 20)
    world.frames["S000"].loc[INDEX[AT + 1], PRICES] = np.nan
    for at in (GONE, END + 59):
        report = world.follow(at)
        assert report["settled"] == {} and report["unsettled"] == ["S000"]
        assert report["lost"] == [] and report["from_last_note"] == []
    assert world.follow(END + 60)["from_last_note"] == ["S000"]


@pytest.mark.parametrize(("missing", "settles"), [(23, True), (24, False)])
def test_a_failed_comparison_download_settles_nothing(world, missing, settles):
    world.sec.notice("S000", DAY)
    world.record()
    world.gone.update(NAMES[-missing:])
    report = world.follow(DUE)
    assert bool(report["settled"]) == settles
    if not settles:
        assert report["unsettled"] == ["S000"] and report["open"] == 1
        assert report["problems"] == [
            f"24 of 230 companies in {world.table.name} have no prices"
        ]
        assert "S000" in report["so_far"] and world.results() == {}
        world.gone.clear()
        assert world.follow(DUE + 1)["settled"]["S000"] == pytest.approx(
            by_hand(world, NAMES), abs=1e-9
        )


def test_a_note_is_not_reported_as_used_when_nothing_settles(world):
    world.sec.notice("S000", DAY)
    world.record()
    world.follow(AT + 20)
    world.gone.update(["S000", *NAMES[-30:]])
    world.follow(DUE)
    report = world.follow(GONE)
    assert report["from_last_note"] == [] and report["unsettled"] == ["S000"]


def test_missing_table_market_and_peers_are_reported(world):
    world.sec.notice("S000", DAY)
    world.record()
    report = world.follow(DUE, {})
    assert report["problems"] == ["S000: no company table to compare with"]
    assert report["unsettled"] == ["S000"]
    # Too few stocks to fit anything.
    few = world.write_table(DAY, NAMES[:150])
    report = world.follow(DUE, {DAY: few})
    assert report["problems"] == ["S000: too few similar stocks to compare with"]
    assert report["unsettled"] == ["S000"] and world.results() == {}
    world.gone.add("SPY")
    assert world.follow(DUE)["problems"] == ["No market prices."]


def test_without_cases_nothing_is_downloaded(world):
    report = world.follow(AT)
    assert report["open"] == 0 and world.downloads == []


def test_score_counts_late_cases_apart_and_needs_thirty_for_a_range():
    forecasts, outcomes = [], []
    for i in range(30):
        q = Question(asset=f"X{i}", target="similar", horizon=63, as_of=DAYS[20 * i])
        body = Forecast(
            question=q,
            arm="late_notice",
            version="1",
            status="ok",
            value=-0.03,
            features={"waited": float(i % 3)},
            code_sha256="c",
        )
        forecasts.append(Recorded(at=close(20 * i), body=body))
        # Ten cases at -8%, bought on time. Twenty at +1%.
        value = -0.08 if i % 3 == 0 else 0.01
        outcomes.append(Recorded(at=close(800), body=Outcome(question=q, value=value)))
    few = late.score(forecasts, outcomes[:29])
    assert few["events"] == 29 and "low_bp" not in few
    assert few["mean_bp"] == pytest.approx(
        round(1e4 * (10 * -0.08 + 19 * 0.01) / 29, 1)
    )
    full = late.score(forecasts, outcomes)
    assert full["events"] == 30 and full["mean_bp"] == -200.0
    assert full["low_bp"] < -200.0 < full["high_bp"]
    assert full["same_day"] == {
        "events": 10,
        "note": "Too few events.",
        "mean_bp": -800.0,
    }
    other = forecasts[0].body.model_copy(update={"version": "2"})
    mixed = [Recorded(at=forecasts[0].at, body=other), *forecasts[1:]]
    assert late.score(mixed, outcomes)["events"] == 29
    assert late.score([], []) == {
        "events": 0,
        "note": "Too few events.",
        "same_day": {"events": 0, "note": "Too few events."},
    }


@pytest.mark.parametrize(
    ("first", "second", "code"),
    [([], [], None), (["a"], [], 1), ([], ["b"], 1)],
)
def test_command(tmp_path, monkeypatch, capsys, first, second, code):
    table = tmp_path / "t.csv"
    table.write_text("ticker,name,sic\n")
    seen = {}

    def record(root, *, edgar):
        return {"problems": first, "missed_deadline": False}

    def follow(root, *, tables):
        seen.update(tables)
        return {"problems": second}

    monkeypatch.setattr(command, "Edgar", object)
    monkeypatch.setattr(late, "record", record)
    monkeypatch.setattr(late, "follow", follow)
    argv = ["x", str(tmp_path), "late", "--table", f"2026-12-23={table}"]
    monkeypatch.setattr(sys, "argv", argv + ["--table", f"2027-01-20={table}"])
    if code:
        with pytest.raises(SystemExit) as stop:
            command.main()
        assert stop.value.code == code
    else:
        command.main()
    assert seen == {date(2026, 12, 23): table, date(2027, 1, 20): table}
    assert capsys.readouterr().out.count("problems") == 2
    # Without a table nothing is followed.
    seen.clear()
    monkeypatch.setattr(sys, "argv", argv[:3])
    if first:
        with pytest.raises(SystemExit):
            command.main()
    else:
        command.main()
    assert seen == {}
    monkeypatch.setattr(sys, "argv", argv[:3] + ["--table", "2026-12-23=nowhere"])
    with pytest.raises(SystemExit) as stop:
        command.main()
    assert stop.value.code == 2


def test_session_arithmetic_of_the_limits():
    assert advance(DAYS[END], 5) == DAYS[GONE] and DAYS[END] == advance(DAY, 63)
