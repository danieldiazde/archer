"""The fair comparison for late reports: a made-up SEC and made-up prices."""

import gzip
import json
import re
import shutil
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
import requests
from test_unseen import Missing

from archer.data.daily import completed_sessions
from archer.events import __main__ as cli
from archer.events import bench, crowd, earnings, fair, late
from archer.events import edgar as sec
from archer.events.edgar import Edgar

NOW = datetime(2021, 9, 20, 22, tzinfo=UTC)
CLOCK = lambda: NOW  # noqa: E731
DAYS = completed_sessions(fair.PRICES_FROM, NOW)[:-5]
INDEX = pd.DatetimeIndex(DAYS)
# Dollars traded per day in the groups large and middle, and too little for any.
LARGE, MIDDLE, THIN = 80e6, 20e6, 1e6


def prices(seed, dollars=LARGE, spread=0.01, days=DAYS):
    rng = np.random.default_rng(seed)
    gap, move = rng.normal(0, spread / 3, len(days)), rng.normal(0, spread, len(days))
    close = 100 * np.exp((gap + move).cumsum())
    opened = close / np.exp(move)
    return pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close) * 1.001,
            "Low": np.minimum(opened, close) * 0.999,
            "Close": close,
            "Adj Close": close,
            "Volume": dollars / close,
        },
        index=pd.DatetimeIndex(days),
    )


def drifted(frame, steps):
    """The same prices with a daily gain added from each session on."""
    factor = np.exp(steps.cumsum())
    frame = frame.copy()
    for column in ("Open", "High", "Low", "Close", "Adj Close"):
        frame[column] *= factor
    frame["Volume"] /= factor
    frame["High"] = frame[["Open", "High", "Close"]].max(axis=1)
    frame["Low"] = frame[["Open", "Low", "Close"]].min(axis=1)
    return frame


def notice(ticker, filed, form="NT 10-K", cik=1):
    return {
        "cik": cik,
        "ticker": ticker,
        "form": form,
        "filed": str(filed),
        "accession": f"{ticker}-{filed}-{form[-1]}",
    }


def lines(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


@pytest.fixture(autouse=True)
def cheap(monkeypatch):
    """Fewer draws, and a comparison with similar stocks among fewer of them. The
    made-up worlds are small, so the least sizes are lowered too."""
    monkeypatch.setattr(fair, "DRAWS", 200)
    monkeypatch.setattr(fair, "FEWEST_EVENTS", 1)
    monkeypatch.setattr(fair, "FEWEST_COMPANIES", 1)
    monkeypatch.setattr(bench, "STOCKS_LEAST", 40)
    monkeypatch.setattr(bench, "PER_NUMBER", 5)


def row_of(day):
    return int(INDEX.searchsorted(pd.Timestamp(day), side="right")) - 1


# The events.


def test_only_the_first_notice_in_a_year_counts():
    day = date(2010, 3, 1)
    rows = [
        notice("A", day + timedelta(days=d))
        for d in (0, 365, 731, 731 + 365, 731 + 365 + 367)
    ]
    rows.append(notice("B", day + timedelta(days=10)))
    found = fair.first_notices(rows[::-1])
    # 366 days after the previous one is new, 365 is not. An ignored one still counts.
    assert [(r["ticker"], r["filed"]) for r in found] == [
        ("A", str(day)),
        ("B", str(day + timedelta(days=10))),
        ("A", str(day + timedelta(days=731))),
        ("A", str(day + timedelta(days=1463))),
    ]


def test_events_agree_with_the_first_study():
    index = INDEX[:900]
    days = DAYS[:900]
    names = [f"N{i:02d}" for i in range(30)]
    frames = {"SPY": prices(1, spread=0.0005, days=days)}
    frames |= {n: prices(10 + i, days=days) for i, n in enumerate(names)}
    frames["N05"] = prices(15, THIN, days=days)
    data = crowd.panels(frames, index)
    rng = np.random.default_rng(2)
    rows = [
        notice(str(name), days[at] + timedelta(days=int(shift)), form)
        for name, at, shift, form in zip(
            rng.choice([*names, "GONE"], 60),
            rng.integers(100, 899, 60),
            rng.integers(0, 3, 60),
            rng.choice(late.FORMS, 60),
            strict=True,
        )
    ]
    rows += [notice("N05", days[500]), notice("GONE2", days[500])]
    rows.append(notice("N29", days[-1]))
    theirs = late.events(data, rows, index)
    ours = fair._events(fair.first_notices(rows), date.min, date.max, index)
    column = pd.Index(data["names"]).get_indexer(ours["ticker"])
    tier = crowd.groups(data["dollars"])
    keep = (column >= 0) & (ours["at"] + 1 < len(index))
    keep &= tier[ours["at"], column] >= 0
    assert len(theirs) > 5 and (~keep).any()
    assert sorted(zip(ours["ticker"][keep], ours["at"][keep], strict=True)) == sorted(
        zip(theirs["ticker"], theirs["at"], strict=True)
    )


def test_a_notice_is_placed_on_the_last_session_up_to_its_filing_date():
    friday = date(2019, 3, 1)
    rows = [notice(f"N{i}", friday + timedelta(days=i)) for i in range(4)]
    table = fair._events(rows, date.min, date.max, INDEX)
    at = row_of(friday)
    assert table["at"].tolist() == [at, at, at, at + 1]
    # A notice after the last frozen price is not part of the study.
    late_one = notice("N9", DAYS[-1] + timedelta(days=1))
    last = notice("N8", DAYS[-1])
    table = fair._events([last, late_one], date.min, date.max, INDEX)
    assert table["ticker"].tolist() == ["N8"]
    with pytest.raises(ValueError, match="older than the prices"):
        fair._events([notice("A", date(2002, 11, 29))], date.min, date.max, INDEX)


def test_both_edges_of_both_parts():
    days = [
        date(2004, 1, 1),
        date(2003, 12, 31),
        date(2004, 1, 2),
        date(2014, 12, 31),
        date(2015, 1, 1),
        date(2015, 1, 2),
    ]
    rows = [notice(f"N{i}", day) for i, day in enumerate(days)]
    found = {
        name: fair._events(rows, first, last, INDEX)["filed"].tolist()
        for name, first, last, _, _ in fair.PARTS
    }
    assert found == {
        "first": ["2015-01-01", "2015-01-02"],
        "second": ["2004-01-01", "2004-01-02", "2014-12-31"],
    }


def test_the_windows_of_the_parts_are_the_registered_ones():
    windows = {name: (start, end) for name, _, _, start, end in fair.PARTS}
    assert windows == {
        "first": (date(2013, 12, 2), date.max),
        "second": (date(2002, 12, 2), date(2015, 4, 30)),
    }


def test_loading_keeps_one_window_and_drops_stocks_without_a_usable_day(tmp_path):
    days = DAYS[:300]
    whole = prices(1, days=days)
    whole.to_csv(tmp_path / "A.csv")
    empty = prices(2, days=days)
    empty.iloc[:200] = np.nan
    empty.to_csv(tmp_path / "B.csv")
    paths = [tmp_path / "A.csv", tmp_path / "B.csv"]
    found = fair._load(paths, days[10], days[199])
    assert list(found) == ["A"]
    assert found["A"].index[[0, -1]].tolist() == list(INDEX[[10, 199]])
    assert list(fair._load(paths, days[10], date.max)) == ["A", "B"]


# A whole made-up market.

LATE = [f"L{i:02d}" for i in range(40)]
OTHERS = [f"O{i:02d}" for i in range(40)]
STOCKS = LATE + OTHERS
SIC = ("2834", "6021")


def moments():
    """A notice by each late company every second year, spread over the months."""
    for i, name in enumerate(LATE):
        day = date(2003, 3, 1) + timedelta(days=(i * 37) % 700)
        while day <= DAYS[-1]:
            yield i, name, day
            day += timedelta(days=731)


@pytest.fixture(scope="module")
def base():
    frames = {"SPY": prices(1, spread=0.0005)}
    for i, name in enumerate(STOCKS):
        frames[name] = prices(100 + i, MIDDLE if i % 2 else LARGE)
    return frames


def freeze(root, frames, names, notices, sic=None):
    (root / "prices").mkdir(parents=True, exist_ok=True)
    for name, frame in frames.items():
        frame.to_csv(root / "prices" / f"{name}.csv")
    (root / "through.txt").write_text(str(DAYS[-1]))
    (root / "priced.json").write_text("{}")
    coverage = {"late_companies": {"2004": {"all": 3, "listed": 2}}}
    (root / "coverage.json").write_text(json.dumps(coverage))
    companies = [{"cik": i + 1, "ticker": n, "name": n} for i, n in enumerate(names)]
    lines(root / "companies.jsonl", companies)
    lines(root / "filings.jsonl", notices)
    sic = sic or {n: SIC[i % 4 // 2] for i, n in enumerate(names)}
    lines(
        root / "industries.jsonl",
        [fair._described(c, sic.get(c["ticker"]), None) for c in companies],
    )
    return root


def world(root, base, loss=lambda day: 0.1):
    """Late companies lose `loss` in log terms in the 63 sessions after a notice."""
    steps = {name: np.zeros(len(DAYS)) for name in STOCKS}
    notices = []
    for i, name, day in moments():
        at = row_of(day)
        steps[name][at + 1 : at + 64] -= loss(day) / 63
        form = "NT 10-K" if len(notices) % 4 == 0 else "NT 10-Q"
        notices.append(notice(name, day, form, i + 1))
    frames = {"SPY": base["SPY"]}
    frames |= {name: drifted(base[name], steps[name]) for name in STOCKS}
    return freeze(root, frames, STOCKS, notices)


@pytest.fixture(scope="module")
def planted(tmp_path_factory, base):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(fair, "DRAWS", 200)
        patch.setattr(fair, "FEWEST_EVENTS", 1)
        patch.setattr(bench, "STOCKS_LEAST", 40)
        patch.setattr(bench, "PER_NUMBER", 5)
        root = world(tmp_path_factory.mktemp("planted"), base)
        report = fair.measure(root)
    return root, report


def copied(planted, tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(planted[0], root)
    (root / "result.json").unlink()
    return root


@pytest.mark.parametrize(
    ("first", "second", "verdict"),
    [
        ("pass", "pass", "pass"),
        ("pass", "inconclusive", "inconclusive"),
        ("pass", "fail", "inconclusive"),
        ("pass", "too few events", "inconclusive"),
        ("inconclusive", "pass", "fail"),
        ("fail", "pass", "fail"),
        ("too few events", "pass", "fail"),
    ],
)
def test_the_two_parts_together(first, second, verdict):
    assert fair._verdict({"verdict": first}, {"verdict": second}) == verdict


# A made-up SEC.


class Page:
    ok, status_code = True, 200

    def __init__(self, body):
        if isinstance(body, bytes):
            self.content = body
        else:
            self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        try:
            return json.loads(self.text)
        except json.JSONDecodeError as exc:
            raise requests.JSONDecodeError(exc.msg, exc.doc, exc.pos) from exc


class Sec:
    """A ticker list and quarterly indexes. Every finished quarter has enough rows."""

    def __init__(self):
        # cik, ticker, title
        self.listed = [(1, "ONE", "One Inc"), (2, "TWO", "Two Inc")]
        self.listed += [(3, "NOREP", "No Report Inc"), (4, "ONE", "Shared Inc")]
        self.rows = {(2003, 1): [(1, "10-K"), (2, "10-Q"), (4, "10-K")]}
        self.rows[2003, 2] = [(1, "NT 10-K"), (3, "NT 10-Q"), (9, "NT 10-Q")]
        self.rows[2004, 1] = [(2, "NT 10-Q"), (4, "NT 10-K"), (1, "NT 10-K/A")]
        self.asked, self.status, self.notices, self.reports = [], {}, 30, 1000

    def get(self, url):
        self.asked.append(url)
        if url in self.status:
            return Missing(self.status[url])
        if url.endswith("company_tickers.json"):
            keys = ("cik_str", "ticker", "title")
            rows = [dict(zip(keys, row, strict=True)) for row in self.listed]
            return Page(dict(enumerate(rows)))
        if found := re.search(r"CIK(\d{10})\.json", url):
            return Page({"sic": SIC[int(found[1]) % 2]})
        year, quarter = map(int, re.search(r"(\d{4})/QTR(\d)", url).groups())
        rows = list(self.rows.get((year, quarter), []))
        filler = sum(form.startswith("NT") for _, form in rows if "/A" not in form)
        rows += [(1000, "NT 10-K")] * (self.notices - filler)
        filler = sum(form in fair.REPORTS for _, form in rows)
        rows += [(1000, "10-Q")] * (self.reports - filler)
        day = f"{year}-{3 * quarter - 1:02d}-11"
        text = ["CIK|Company Name|Form Type|Date Filed|Filename"] + [
            f"{cik}|C|{form}|{day}|edgar/data/{cik}/{cik}-{year}-{quarter}-{n}.txt"
            for n, (cik, form) in enumerate(rows)
        ]
        return Page(gzip.compress("\n".join(text).encode()))


def index_url(year, quarter):
    return f"{sec.ARCHIVES}/full-index/{year}/QTR{quarter}/master.gz"


def serve(monkeypatch, site):
    monkeypatch.setattr(sec.time, "sleep", lambda s: None)
    monkeypatch.setattr(
        sec.requests.Session, "get", lambda s, url, timeout: site.get(url)
    )
    return Edgar("a@b.c")


TODAY = date(2004, 5, 20)


def test_collect_keeps_listed_companies_that_report(tmp_path, monkeypatch):
    site = Sec()
    edgar = serve(monkeypatch, site)
    report = fair.collect(edgar, tmp_path, today=TODAY)
    indexes = [u for u in site.asked if "full-index" in u]
    assert indexes == [index_url(y, q) for y in (2003, 2004) for q in range(1, 5)][:6]
    assert report == {
        "companies": 2,
        "filings": 2,
        "shared_tickers": 1,
        "late_companies": {
            "2003": {"all": 4, "listed": 2},
            "2004": {"all": 3, "listed": 2},
        },
        "only": None,
        "quarters": None,
    }
    companies = [json.loads(x) for x in (tmp_path / "companies.jsonl").open()]
    # NOREP filed a notice but no report. The second ONE is left out.
    assert companies == [
        {"cik": 1, "ticker": "ONE", "name": "One Inc"},
        {"cik": 2, "ticker": "TWO", "name": "Two Inc"},
    ]
    filings = [json.loads(x) for x in (tmp_path / "filings.jsonl").open()]
    assert [(f["ticker"], f["form"], f["filed"]) for f in filings] == [
        ("ONE", "NT 10-K", "2003-05-11"),
        ("TWO", "NT 10-Q", "2004-02-11"),
    ]
    assert set(filings[0]) == {"cik", "form", "filed", "accession", "ticker"}
    site.asked.clear()
    assert fair.collect(edgar, tmp_path) == report and not site.asked
    with pytest.raises(ValueError, match="other limits"):
        fair.collect(edgar, tmp_path, only=["ONE"])


@pytest.mark.parametrize("status", [403, 404])
def test_the_newest_quarter_may_be_missing(tmp_path, monkeypatch, status):
    site = Sec()
    site.status[index_url(2004, 2)] = status
    report = fair.collect(serve(monkeypatch, site), tmp_path, today=TODAY)
    assert report["companies"] == 2


@pytest.mark.parametrize(
    ("quarter", "status"), [((2004, 1), 403), ((2003, 3), 404), ((2004, 2), 400)]
)
def test_any_other_missing_index_is_an_error(tmp_path, monkeypatch, quarter, status):
    site = Sec()
    site.status[index_url(*quarter)] = status
    with pytest.raises(requests.HTTPError):
        fair.collect(serve(monkeypatch, site), tmp_path, today=TODAY)
    assert not (tmp_path / "coverage.json").exists()


@pytest.mark.parametrize(("notices", "reports"), [(29, 1000), (30, 999)])
def test_a_damaged_quarter_is_named(tmp_path, monkeypatch, notices, reports):
    site = Sec()
    site.notices, site.reports = notices, reports
    site.rows = {}
    with pytest.raises(ValueError, match="2003 quarter 1 is damaged"):
        fair.collect(serve(monkeypatch, site), tmp_path, today=TODAY)


def test_the_current_quarter_may_be_thin(tmp_path, monkeypatch):
    site = Sec()
    edgar = serve(monkeypatch, site)
    real = site.get

    def get(url):
        if url == index_url(2004, 2):
            return Page(b"1|C|NT 10-K|2004-04-02|edgar/data/1/x.txt\n")
        return real(url)

    site.get = get
    assert fair.collect(edgar, tmp_path, today=TODAY)["filings"] == 3


def test_a_short_check_reads_only_some_tickers_and_quarters(tmp_path, monkeypatch):
    site = Sec()
    edgar = serve(monkeypatch, site)
    with pytest.raises(ValueError, match="NOPE"):
        fair.collect(edgar, tmp_path, only=["NOPE"], quarters=[(2003, 1)])
    assert not any("full-index" in u for u in site.asked)
    report = fair.collect(
        edgar, tmp_path, today=TODAY, only=["TWO"], quarters=[(2003, 1)]
    )
    assert report["companies"] == 1 and report["quarters"] == [[2003, 1]]
    assert [u for u in site.asked if "full-index" in u] == [index_url(2003, 1)]


# Prices.


def listed(root, names, notices=()):
    root.mkdir(parents=True, exist_ok=True)
    (root / "coverage.json").write_text("{}")
    rows = [{"cik": i + 1, "ticker": n, "name": n} for i, n in enumerate(names)]
    lines(root / "companies.jsonl", rows)
    lines(root / "filings.jsonl", notices)


def feed(monkeypatch, frames):
    asked = []

    def download(symbols, sessions):
        asked.append((sorted(symbols), sessions))
        return {s: frames[s] for s in symbols if s in frames}

    monkeypatch.setattr(earnings, "download", download)
    return asked


def test_prices_come_in_parts_that_a_run_can_stop_between(tmp_path, monkeypatch):
    names = [f"A{i}" for i in range(7)]
    listed(tmp_path, names, [notice("A6", date(2010, 1, 4))])
    frames = {n: prices(i) for i, n in enumerate(["SPY", *names])}
    frames["A1"] = prices(1, THIN)
    frames["A2"] = prices(2, 2e6)
    del frames["A4"]
    asked = feed(monkeypatch, frames)
    monkeypatch.setattr(fair, "PART", 3)
    (tmp_path / "priced.json").write_text("{}")
    report = fair.save_prices(tmp_path, clock=CLOCK, until=lambda: True)
    # The first part, the market and the notices' tickers. A3 to A5 are left.
    assert asked[0][0] == ["A0", "A1", "A2", "A6", "SPY"]
    assert report == {"saved": 5, "missing": [], "left": 3}
    assert not (tmp_path / "priced.json").exists()
    with pytest.raises(ValueError, match="fair-prices"):
        fair._price_files(tmp_path)
    asked.clear()
    report = fair.save_prices(tmp_path, clock=CLOCK)
    assert asked[0][0] == ["A3", "A4", "A5"]
    assert report == {"saved": 7, "missing": ["A4"], "left": 0}
    assert json.loads((tmp_path / "priced.json").read_text()) == report
    assert asked[0][1][0] == date(2002, 12, 2) and asked[0][1][-1] == DAYS[-1]
    assert (tmp_path / "thin.txt").read_text().split() == ["A1"]
    assert not (tmp_path / "prices" / "A1.csv").exists()
    assert (tmp_path / "prices" / "A2.csv").exists()
    # A new call removes the marker first, also if it then breaks.
    monkeypatch.setattr(earnings, "download", None)
    with pytest.raises(TypeError):
        fair.save_prices(tmp_path, clock=CLOCK)
    assert not (tmp_path / "priced.json").exists()


# Industries.


class Client:
    """Company pages by number: a body, or a status that the page answers with."""

    def __init__(self, bad=None):
        self.bad, self.asked = bad or {}, []

    def about(self, cik):
        self.asked.append(cik)
        found = self.bad.get(cik, {"sic": "2834"})
        if isinstance(found, int):
            raise requests.HTTPError(str(found), response=Missing(found))
        if isinstance(found, str):
            return Page(found).json()
        return found


def priced(root, count):
    names = [f"A{i:03d}" for i in range(count)]
    listed(root, [*names, "SPY", "UNPRICED"])
    (root / "prices").mkdir()
    for name in [*names, "SPY"]:
        (root / "prices" / f"{name}.csv").write_text("")
    (root / "priced.json").write_text("{}")
    return root


def industries(root):
    path = root / "industries.jsonl"
    return {r["cik"]: r for r in (json.loads(x) for x in path.open())}


def test_every_priced_company_is_asked_once(tmp_path):
    root = priced(tmp_path, 200)
    rows = [json.loads(x) for x in (root / "companies.jsonl").open()]
    rows[5]["name"] = "Gold ETF"
    lines(root / "companies.jsonl", rows)
    client = Client({2: 404, 3: {"name": "x"}, 4: ["a list"]})
    stop = iter([False, False, True])
    report = fair.describe(client, root, until=lambda: next(stop))
    assert report == {"companies": 200, "left": 199, "unknown": 0}
    report = fair.describe(client, root)
    assert report == {"companies": 200, "left": 0, "unknown": 3}
    # The 404 of the stopped run was not saved, so it is asked again.
    assert client.asked == [1, 2, *range(2, 201)]
    found = industries(root)
    assert found[1] == {
        "cik": 1,
        "ticker": "A000",
        "sic": "2834",
        "fund": False,
        "note": None,
    }
    assert found[2]["note"] == "not found" and found[2]["sic"] is None
    assert found[3]["note"] == found[4]["note"] == "unexpected page"
    assert found[6]["fund"] and not found[5]["fund"]


@pytest.mark.parametrize("body", [500, 403, "<p>Too many requests.</p>"])
def test_two_in_a_hundred_failed_pages_are_saved_as_unknown(tmp_path, body):
    root = priced(tmp_path, 100)
    report = fair.describe(Client({3: body, 50: body}), root)
    assert report == {"companies": 100, "left": 0, "unknown": 2}
    assert industries(root)[3]["note"].startswith("does not load")


@pytest.mark.parametrize(
    "bad",
    [
        dict.fromkeys((3, 50, 70), 500),
        dict.fromkeys((3, 50, 70), 404),
        dict.fromkeys((3, 50, 70), {"name": "x"}),
        {3: 500, 50: 404, 70: ["a list"]},
    ],
)
def test_more_unusable_pages_than_that_are_not_saved(tmp_path, bad):
    root = priced(tmp_path, 100)
    with pytest.raises(RuntimeError, match="3 of 100 companies"):
        fair.describe(Client(bad), root)
    assert sorted(industries(root)) == sorted(set(range(1, 101)) - set(bad))
    assert fair.describe(Client(), root) == {
        "companies": 100,
        "left": 0,
        "unknown": 0,
    }


@pytest.mark.parametrize("late_page", [{}, {71: 404}])
def test_unusable_pages_saved_earlier_count_too(tmp_path, late_page):
    root = priced(tmp_path, 100)
    rows = [json.loads(x) for x in (root / "companies.jsonl").open()]
    old = [fair._unknown(c, "unexpected page") for c in rows[:2]]
    if not late_page:
        old.append(fair._unknown(rows[2], "not found"))
    lines(root / "industries.jsonl", old)
    with pytest.raises(RuntimeError, match="3 of 100 companies"):
        fair.describe(Client(late_page), root)
    assert 71 not in industries(root) or not late_page


def test_five_failures_in_a_row_mean_that_the_sec_is_down(tmp_path):
    root = priced(tmp_path, 20)
    client = Client(dict.fromkeys(range(5, 21), 500))
    with pytest.raises(RuntimeError, match="does not answer"):
        fair.describe(client, root)
    assert client.asked == list(range(1, 10)) and len(industries(root)) == 4


@pytest.mark.parametrize("body", [{"name": "x"}, ["a list"], {"sic": "1"}])
def test_pages_of_another_shape_in_a_row_stop_the_run(tmp_path, body):
    root = priced(tmp_path, 400)
    client = Client(dict.fromkeys(range(5, 10), body))
    if "sic" in body:
        assert fair.describe(client, root)["unknown"] == 0
        return
    with pytest.raises(RuntimeError, match="does not answer"):
        fair.describe(client, root)
    assert client.asked == list(range(1, 10))


def test_missing_pages_in_a_row_are_answers(tmp_path):
    root = priced(tmp_path, 600)
    # Five 404s are not a silent SEC, and one between failures starts the count again.
    bad = dict.fromkeys(range(5, 10), 404) | dict.fromkeys((20, 21, 23, 24, 25), 500)
    report = fair.describe(Client(bad | {22: 404}), root)
    assert report == {"companies": 600, "left": 0, "unknown": 11}


@pytest.mark.parametrize("noted", [2, 3])
def test_measure_refuses_too_many_noted_companies(tmp_path, monkeypatch, noted):
    root = priced(tmp_path, 100)
    companies = [json.loads(x) for x in (root / "companies.jsonl").open()]
    rows = [fair._described(c, "2834", None) for c in companies]
    rows[:noted] = [fair._unknown(c, "not found") for c in companies[:noted]]
    lines(root / "industries.jsonl", rows)
    lines(root / "filings.jsonl", [])
    (root / "through.txt").write_text(str(DAYS[-1]))
    (root / "coverage.json").write_text("{}")

    class Reached(Exception):
        pass

    def reached(*args):
        raise Reached

    monkeypatch.setattr(earnings, "frozen_sessions", reached)
    wanted = (Reached, None) if noted == 2 else (ValueError, "3 of 100 companies")
    with pytest.raises(wanted[0], match=wanted[1]):
        fair.measure(root)


def test_five_broken_pages_between_saved_ones_are_not_in_a_row(tmp_path):
    root = priced(tmp_path, 400)
    bad = dict.fromkeys((10, 20, 30, 40, 50), 500)
    stop = iter([False] * 60 + [True])
    fair.describe(Client(bad), root, until=lambda: next(stop))
    # The next run meets the five broken pages of the first one again, with only
    # saved companies between them.
    report = fair.describe(Client(bad), root)
    assert report == {"companies": 400, "left": 0, "unknown": 5}


def test_a_stopped_run_saves_no_failed_page(tmp_path):
    root = priced(tmp_path, 10)
    stop = iter([False] * 5 + [True])
    report = fair.describe(Client({2: 500}), root, until=lambda: next(stop))
    assert report == {"companies": 10, "left": 6, "unknown": 0}
    assert 2 not in industries(root)


# Commands.


def test_the_commands_run_from_collect_to_measure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fair, "FEWEST_EVENTS", 0)
    site = Sec()
    serve(monkeypatch, site)
    now = datetime.now(UTC).date()
    site.status[index_url(now.year, (now.month + 2) // 3)] = 403
    monkeypatch.setenv("SEC_CONTACT", "a@b.c")
    days = completed_sessions(fair.PRICES_FROM, datetime.now(UTC))
    names = ("SPY", "ONE", "TWO")
    feed(monkeypatch, {n: prices(i, days=days) for i, n in enumerate(names)})

    def run(*command):
        monkeypatch.setattr(sys, "argv", ["events", str(tmp_path), *command])
        cli.main()
        return json.loads(capsys.readouterr().out)

    assert run("fair-collect")["companies"] == 2
    assert run("fair-prices") == {"saved": 3, "missing": [], "left": 0}
    assert run("fair-companies") == {"companies": 2, "left": 0, "unknown": 0}
    report = run("fair-measure")
    assert report["verdict"] == "fail"
    assert report["second"]["verdict"] == "too few events"
    assert json.loads((tmp_path / "result.json").read_text()) == report


def test_the_command_passes_some_tickers_on(tmp_path, monkeypatch, capsys):
    seen = []
    monkeypatch.setenv("SEC_CONTACT", "a@b.c")
    monkeypatch.setattr(fair, "collect", lambda *a, **k: seen.append(k) or {})
    argv = ["events", str(tmp_path), "fair-collect", "--only", "AAPL", "WMT"]
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    assert seen == [{"only": ["AAPL", "WMT"]}]


# Evidence and thin data.

REGISTERED = (fair.FEWEST_COMPANIES, fair.FEWEST_EVENTS, fair.MOST_WITHOUT_PRICES)


def table(root):
    return pd.read_csv(root / "events.csv.gz")


def test_the_least_sizes_are_the_registered_ones():
    assert REGISTERED == (4000, 300, 0.15)


@pytest.mark.parametrize("side", ["late", "others"])
@pytest.mark.parametrize("lost", [3, 4])
def test_too_many_companies_without_prices_stop_the_study(
    tmp_path, monkeypatch, side, lost
):
    names = [f"A{i:02d}" for i in range(40)]
    listed(tmp_path, [*names, "SPY"], [notice(n, DAYS[0]) for n in names[:20]])
    (tmp_path / "prices").mkdir()
    gone = names[:lost] if side == "late" else names[20 : 20 + lost]
    for name in set(names) - set(gone):
        (tmp_path / "prices" / f"{name}.csv").write_text("")
    (tmp_path / "prices" / "SPY.csv").write_text("")
    (tmp_path / "priced.json").write_text("{}")
    (tmp_path / "through.txt").write_text(str(DAYS[-1]))
    companies = [json.loads(x) for x in (tmp_path / "companies.jsonl").open()]
    lines(
        tmp_path / "industries.jsonl",
        [fair._described(c, "2834", None) for c in companies],
    )
    expected = {"late": [0, 20], "others": [0, 20]}
    expected[side] = [lost, 20]
    assert fair.missing(tmp_path) == expected

    class Reached(Exception):
        pass

    def reached(*args):
        raise Reached

    monkeypatch.setattr(earnings, "frozen_sessions", reached)
    # 3 of 20 is exactly 15%.
    wanted = (Reached, None) if lost == 3 else (ValueError, f"4 of 20 {side}")
    with pytest.raises(wanted[0], match=wanted[1]):
        fair.measure(tmp_path)


def test_missing_prices_are_counted_only_when_the_prices_are_done(tmp_path):
    listed(tmp_path, ["A"])
    with pytest.raises(ValueError, match="fair-prices"):
        fair.missing(tmp_path)


@pytest.mark.parametrize("least", [2, 3])
def test_a_collection_that_is_too_small_saves_nothing(tmp_path, monkeypatch, least):
    monkeypatch.setattr(fair, "FEWEST_COMPANIES", least)
    edgar = serve(monkeypatch, Sec())
    if least == 2:
        assert fair.collect(edgar, tmp_path, today=TODAY)["companies"] == 2
        return
    with pytest.raises(ValueError, match="Only 2 companies"):
        fair.collect(edgar, tmp_path, today=TODAY)
    assert not list(tmp_path.iterdir())
    # A short check is allowed to be small.
    assert fair.collect(edgar, tmp_path, today=TODAY, only=["TWO"])["companies"] == 1
    other = tmp_path / "quarters"
    assert fair.collect(edgar, other, quarters=[(2003, 1)])["companies"] == 2


# Measuring a whole made-up market takes seconds, so these tests come last.


def test_a_loss_after_notices_in_both_parts_passes(planted):
    root, report = planted
    assert report["verdict"] == "pass"
    assert report["first"]["verdict"] == report["second"]["verdict"] == "pass"
    assert report["first"]["main_bp"] > 500 and report["second"]["main_bp"] > 500
    first, second = report["secondary"]["first"], report["secondary"]["second"]
    names = {"5_sessions", "21_sessions", "annual", "quarterly", "plain"}
    assert set(second) == names
    assert set(first) == names | {"before_2021", "from_2021"}
    assert first["5_sessions"]["main_bp"] < first["21_sessions"]["main_bp"]
    assert first["21_sessions"]["main_bp"] < report["first"]["main_bp"]
    for part, found in (("first", first), ("second", second)):
        events = report[part]["events"]
        assert found["annual"]["events"] + found["quarterly"]["events"] == events
        assert found["annual"]["events"] < found["quarterly"]["events"]
    split = first["before_2021"]["events"] + first["from_2021"]["events"]
    assert split == report["first"]["events"] and first["from_2021"]["events"] > 0
    days = [day for _, _, day in moments()]
    assert report["notices"] == len(days)
    assert report["first_notices"] == {
        "first": sum(day.year >= 2015 for day in days),
        "second": sum(2004 <= day.year <= 2014 for day in days),
    }
    assert report["companies"] == report["stocks"] == 80
    assert report["funds"] == report["without_industry"] == 0
    assert report["late_companies"] == {"2004": {"all": 3, "listed": 2}}
    assert report["missing_prices"] == {"late": [0, 40], "others": [0, 40]}
    assert report["prices_through"] == str(DAYS[-1])
    assert report["tries"] == bench.ATTEMPTS
    assert report["lucky_chance"] == round(1 - 0.975**bench.ATTEMPTS, 4)
    frame = pd.read_csv(root / "events.csv.gz")
    assert list(frame.columns) == [
        "part",
        "ticker",
        "cik",
        "accession",
        "form",
        "filed",
        "session",
        "group",
        "beyond_market",
        "beyond_group",
        "beyond_similar",
    ]
    assert Counter(frame["part"]) == Counter(report["first_notices"])
    assert set(frame["group"]) == {"large", "middle"}
    row = frame.iloc[0]
    assert row["session"] == str(DAYS[row_of(row["filed"])])


def test_the_saved_returns_are_the_ones_that_are_averaged(planted):
    root, report = planted
    lines_ = table(root)
    for part, found in lines_.groupby("part"):
        similar, plain = found["beyond_similar"], found["beyond_group"]
        assert similar.count() == report[part]["events"]
        assert -1e4 * similar.mean() == pytest.approx(report[part]["main_bp"], abs=0.06)
        secondary = report["secondary"][part]["plain"]
        assert plain.count() == secondary["events"]
        assert -1e4 * plain.mean() == pytest.approx(secondary["main_bp"], abs=0.06)
    text = gzip.decompress((root / "events.csv.gz").read_bytes()).decode()
    assert re.search(r",-?0\.\d{6}\r?\n", text) and not re.search(r"\.\d{7}", text)
    # One event against the market, from the files.
    one = lines_.dropna().iloc[0]
    gains = []
    for name in (one["ticker"], "SPY"):
        frame = pd.read_csv(
            root / "prices" / f"{name}.csv", index_col=0, parse_dates=True
        )
        at = frame.index.get_loc(pd.Timestamp(one["session"]))
        later, first = frame.iloc[at + 63], frame.iloc[at + 1]
        opened = first["Open"] * first["Adj Close"] / first["Close"]
        gains.append(later["Adj Close"] / opened - 1)
    assert one["beyond_market"] == pytest.approx(gains[0] - gains[1], abs=1e-6)
    # A notice too near the last price has no return to show.
    last = lines_[lines_["session"] > str(DAYS[-63])]
    assert len(last) and last.filter(like="beyond").isna().all().all()


@pytest.mark.parametrize(
    ("loss", "verdict"),
    [
        (lambda day: 0.1 if day.year >= 2015 else 0.0, "inconclusive"),
        (lambda day: 0.1 if day.year < 2015 else 0.0, "fail"),
        # Late companies that do better never pass.
        (lambda day: -0.1, "fail"),
    ],
    ids=["only since 2015", "only before 2015", "they do better"],
)
def test_the_verdicts(base, tmp_path, loss, verdict):
    report = fair.measure(world(tmp_path, base, loss))
    assert report["verdict"] == verdict


def test_every_judge_gets_the_registered_plan(planted, tmp_path, monkeypatch):
    root = copied(planted, tmp_path)
    seen = []

    def judge(signals, data, index, plan, *, draws):
        seen.append((signals, data, index, plan, draws))
        return {"verdict": "pass", "events": 1000}

    monkeypatch.setattr(bench, "judge", judge)
    fair.measure(root)
    assert len(seen) == 8 + 6
    for part in (seen[:8], seen[8:]):
        main, five, soon, annual, quarterly, plain = part[:6]
        assert main[3] == bench.Plan("avoid", horizon=63, small_bp=75.0)
        assert [five[3].horizon, soon[3].horizon] == [5, 21]
        assert five[3].small_bp == 75.0 and main[4] == 200
        assert annual[3] == quarterly[3] == plain[3] == main[3]
        assert plain[1] is not main[1] and annual[1] is main[1]
        assert list(main[0].columns) == ["ticker", "at"]
    assert not {"move", "volume"} & set(seen[0][1])
    assert seen[0][2][0] == pd.Timestamp("2013-12-02")
    assert seen[8][2][[0, -1]].tolist() == list(
        pd.to_datetime(["2002-12-02", "2015-04-30"])
    )
    assert "\nDRAWS = 5000\n" in fair.Path(fair.__file__).read_text()


def test_funds_are_on_neither_side_and_the_market_does_no_harm(
    planted, tmp_path, monkeypatch
):
    root = copied(planted, tmp_path)
    with (root / "companies.jsonl").open("a") as out:
        out.write(json.dumps({"cik": 99, "ticker": "SPY", "name": "SPY"}) + "\n")
    rows = [json.loads(x) for x in (root / "industries.jsonl").open()]
    rows[0]["fund"], rows[1]["sic"] = True, None
    lines(root / "industries.jsonl", rows)
    seen = []
    real = bench.neutral

    def neutral(data, frames, index, sectors):
        seen.append((dict(data), sectors, real(data, frames, index, sectors)))
        return seen[-1][2]

    monkeypatch.setattr(bench, "neutral", neutral)
    report = fair.measure(root)
    for data, sectors, similar in seen:
        assert list(data["names"][:2]) == ["L00", "L01"]
        assert "SPY" not in data["names"]
        assert np.isnan(data["dollars"][:, 0]).all()
        assert not np.isnan(data["dollars"][:, 1]).all()
        assert np.isnan(similar["return_63"][:, 0]).all()
        assert "L01" not in sectors and sectors["L02"] != sectors["L00"]
    assert report["funds"] == 1 and report["without_industry"] == 1
    assert report["companies"] == report["stocks"] == 80
    own = sum(name == "L00" for _, name, _ in moments())
    lost = sum(
        report[p]["dropped"].get("no trading group", 0) for p in ("first", "second")
    )
    assert lost >= own - 1
    frame = pd.read_csv(root / "events.csv.gz")
    assert frame[frame["ticker"] == "L00"]["group"].isna().all()


def values(root, monkeypatch):
    """Each event's value beyond similar stocks, by part, ticker and row."""
    seen = []
    real = bench.judge

    def judge(signals, data, index, plan, *, draws):
        seen.append((signals, data, index, plan))
        return real(signals, data, index, plan, draws=1)

    monkeypatch.setattr(bench, "judge", judge)
    (root / "result.json").unlink(missing_ok=True)
    fair.measure(root)
    monkeypatch.setattr(bench, "judge", real)
    found = {}
    for signals, data, index, plan in (seen[0], seen[8]):
        table = bench._measure(signals, data, index, plan, Counter())
        for at, column, value in zip(
            table["at"], table["column"], table["value"], strict=True
        ):
            found[index[at], data["names"][column]] = value
    return found


def disturb(root, rows):
    rng = np.random.default_rng(6)
    for path in sorted((root / "prices").glob("[LO]*.csv")):
        frame = pd.read_csv(path, index_col=0, parse_dates=True)
        chosen = rows(frame.index)
        steps = np.where(chosen, rng.normal(0, 0.03, len(frame)), 0)
        frame = frame.astype(float)
        frame.loc[chosen] = drifted(frame, steps).loc[chosen]
        frame.to_csv(path)


def test_nothing_after_the_holding_period_changes_an_event(
    planted, tmp_path, monkeypatch
):
    root = copied(planted, tmp_path)
    before = values(root, monkeypatch)
    # 63 sessions after the last notice of 2008 end before this day.
    cut = pd.Timestamp("2009-07-01")
    disturb(root, lambda days: np.asarray(days > cut))
    after = values(root, monkeypatch)
    early = [key for key in before if INDEX[INDEX.get_loc(key[0]) + 63] <= cut]
    assert len(early) > 80
    for key in early:
        assert after[key] == pytest.approx(before[key], abs=1e-10), key
    assert any(abs(after[k] - before[k]) > 1e-3 for k in before if k[0] > cut)


def test_prices_before_a_notice_may_change_its_comparison(
    planted, tmp_path, monkeypatch
):
    root = copied(planted, tmp_path)
    before = values(root, monkeypatch)
    disturb(root, lambda days: np.asarray(days < pd.Timestamp("2008-06-02")))
    after = values(root, monkeypatch)
    near = [k for k in before if date(2008, 7, 1) < k[0].date() < date(2009, 3, 1)]
    assert near and any(abs(after[k] - before[k]) > 1e-3 for k in near)


def test_a_notice_before_a_part_still_counts_as_an_earlier_one(planted, tmp_path):
    root = copied(planted, tmp_path)
    rows = [json.loads(x) for x in (root / "filings.jsonl").open()]
    rows = [r for r in rows if r["ticker"] != "L00"]
    rows += [notice("L00", date(2014, 12, 1)), notice("L00", date(2015, 3, 2))]
    lines(root / "filings.jsonl", rows)
    fair.measure(root)
    found = table(root)
    found = found[found["ticker"] == "L00"]
    assert found[["part", "filed"]].values.tolist() == [["second", "2014-12-01"]]


def test_the_group_is_the_one_of_the_day_of_the_decision(planted, tmp_path):
    root = copied(planted, tmp_path)
    day = date(2016, 3, 1)
    at = row_of(day)
    # The median of 63 sessions is high from the 32nd high one. L00 reaches it just
    # on this day, and L01 loses it just after.
    for name, high in (("L00", slice(at - 32, None)), ("L01", slice(at - 63, at - 31))):
        path = root / "prices" / f"{name}.csv"
        frame = pd.read_csv(path, index_col=0, parse_dates=True)
        dollars = np.full(len(frame), 2e7)
        dollars[high] = 1e8
        frame["Volume"] = dollars / frame["Close"]
        frame.to_csv(path)
    rows = [json.loads(x) for x in (root / "filings.jsonl").open()]
    rows = [r for r in rows if r["ticker"] not in ("L00", "L01")]
    lines(root / "filings.jsonl", rows + [notice("L00", day), notice("L01", day)])
    fair.measure(root)
    found = table(root).set_index("ticker")
    assert found.loc[["L00", "L01"], "group"].tolist() == ["large", "large"]


def test_early_and_late_years_are_not_swapped(base, tmp_path):
    report = fair.measure(world(tmp_path, base, lambda day: 0.1 * (day.year < 2021)))
    first = report["secondary"]["first"]
    assert first["before_2021"]["main_bp"] > 500
    assert abs(first["from_2021"]["main_bp"]) < 250


def test_falling_stocks_that_file_late_show_no_loss_beside_similar_ones(tmp_path):
    frames = {"SPY": prices(1, spread=0.0005)}
    # Each stock has its own steady drift, and only the weakest ever file late.
    for i, name in enumerate(STOCKS):
        steps = np.full(len(DAYS), 0.004 * (i / len(STOCKS) - 0.5))
        frames[name] = drifted(prices(100 + i, spread=0.004), steps)
    notices = [notice(name, day, cik=i + 1) for i, name, day in moments() if i < 24]
    report = fair.measure(freeze(tmp_path, frames, STOCKS, notices))
    for part in ("first", "second"):
        plain = report["secondary"][part]["plain"]["main_bp"]
        assert plain > 500, "A loss against the trading group."
        assert abs(report[part]["main_bp"]) < plain / 4
    assert report["verdict"] == "fail"


def test_every_sudden_change_of_the_whole_files_is_saved(
    planted, tmp_path, monkeypatch
):
    root = copied(planted, tmp_path)
    (root / "sudden.json.gz").unlink()
    # Long before the first part starts, and in a file that no notice names.
    frame = prices(7)
    frame.iloc[300:, :5] *= 4.0
    frame.to_csv(root / "prices" / "EXTRA.csv")
    read, real = [], pd.read_csv

    def read_csv(*args, **kwargs):
        read.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(pd, "read_csv", read_csv)
    fair.measure(root)
    paths = sorted((root / "prices").glob("*.csv"))
    assert len(read) == 2 * len(paths)
    content = gzip.decompress((root / "sudden.json.gz").read_bytes())
    saved = json.loads(content)
    expected = []
    for path in paths:
        expected += fair.sudden(path.stem, real(path, index_col=0, parse_dates=True))
    assert saved == expected
    assert [(r["ticker"], r["session"]) for r in saved] == [("EXTRA", str(DAYS[300]))]


def test_too_few_events_in_the_first_part_save_nothing(planted, tmp_path, monkeypatch):
    root = copied(planted, tmp_path)
    for name in ("events.csv.gz", "sudden.json.gz"):
        (root / name).unlink()
    events = planted[1]["first"]["events"]
    monkeypatch.setattr(fair, "FEWEST_EVENTS", events + 1)
    with pytest.raises(ValueError, match=f"Only {events} usable events"):
        fair.measure(root)
    saved = ("result.json", "events.csv.gz", "sudden.json.gz")
    assert not any((root / name).exists() for name in saved)
    monkeypatch.setattr(fair, "FEWEST_EVENTS", events)
    assert fair.measure(root)["first"]["events"] == events


def test_measuring_needs_every_step_and_gives_the_same_twice(
    planted, tmp_path, monkeypatch
):
    root = copied(planted, tmp_path)
    for name, step in (
        ("coverage.json", "fair-collect"),
        ("priced.json", "fair-prices"),
    ):
        content = (root / name).read_text()
        (root / name).unlink()
        with pytest.raises(ValueError, match=step):
            fair.measure(root)
        (root / name).write_text(content)
    path = root / "industries.jsonl"
    whole = path.read_text()
    path.write_text("".join(whole.splitlines(keepends=True)[:-2]))
    with pytest.raises(ValueError, match="2 are left"):
        fair.measure(root)
    path.write_text(whole)
    assert not (root / "result.json").exists()

    # The same inputs give the planted result, byte for byte.
    report = planted[1]
    assert fair.measure(root) == report
    assert (root / "result.json").read_bytes() == (
        planted[0] / "result.json"
    ).read_bytes()
    monkeypatch.setattr(bench, "judge", None)
    assert fair.measure(root) == report
    for name in (
        "companies.jsonl",
        "filings.jsonl",
        "coverage.json",
        "through.txt",
        "industries.jsonl",
        "prices/L00.csv",
    ):
        changed = root / name
        content = changed.read_bytes()
        if name.endswith((".json", ".jsonl")):
            changed.write_bytes(content.replace(b": ", b":  ", 1))
        else:
            changed.write_bytes(content + b"\n")
        with pytest.raises(ValueError, match="inputs changed"):
            fair.measure(root)
        changed.write_bytes(content)
    assert fair.measure(root) == report
