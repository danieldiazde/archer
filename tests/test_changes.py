"""The study of rewritten reports: a made-up SEC, made-up prices, made-up reports."""

import json
import re
import shutil
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from itertools import product

import numpy as np
import pandas as pd
import pytest
from test_events import Reply as Page
from test_unseen import Missing

from archer.data.daily import completed_sessions
from archer.events import __main__ as cli
from archer.events import bench, changes, crowd, earnings
from archer.events import edgar as sec
from archer.events.edgar import NEW_YORK, Edgar, Pace
from archer.sessions import market_hours

NOW = datetime(2023, 9, 20, 22, tzinfo=UTC)
CLOCK = lambda: NOW  # noqa: E731
DAYS = completed_sessions(changes.PRICES_FROM, NOW)[:-5]
INDEX = pd.DatetimeIndex(DAYS)
PLACE = {day: i for i, day in enumerate(DAYS)}
# Dollars traded per day in the groups large, middle and small.
LARGE, MIDDLE, SMALL = 80e6, 20e6, 5e6
# 2,000 different words.
VOCABULARY = [
    "".join(x) for x in product("bcdfghjklmnprstv", "aeiou", "npqrs", "tvwxz")
]
SIC = ("2834", "3571", "6021", "4911")


def stamp(day, hour=16, minute=30):
    local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=NEW_YORK)
    return local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def prices(seed, dollars=LARGE, spread=0.01):
    rng = np.random.default_rng(seed)
    gap, move = rng.normal(0, spread / 3, len(DAYS)), rng.normal(0, spread, len(DAYS))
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
        index=INDEX,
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


def freeze(root, frames):
    (root / "prices").mkdir(parents=True, exist_ok=True)
    for name, frame in frames.items():
        frame.to_csv(root / "prices" / f"{name}.csv")
    (root / "through.txt").write_text(str(DAYS[-1]))
    (root / "priced.json").write_text("{}")


def listed(root, names):
    rows = [{"cik": i + 1, "ticker": n, "name": n} for i, n in enumerate(names)]
    root.mkdir(parents=True, exist_ok=True)
    (root / "companies.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


# The words of a report.


def test_words_are_what_a_reader_sees():
    page = """<html><head><title>headtitle</title></head><body>
    <ix:header><ix:hidden>hiddenfact</ix:hidden></ix:header>
    <script type="x">var scripted</script><style>.styled{}</style>
    <!-- commented <p>out</p> -->
    <div style="color:red; DISPLAY : none">unshown <div>nested</div> tail</div>
    <span style='font:x;display:none'>secretly</span>
    <p><font>I</font>NCOME Taxes</p><table><tr><td>joined</td><td>cells</td></tr>
    </table>profit&nbsp;margin &#8217;loss&#x2019; 2024 12345 of an is ab1cd the
    </body></html>"""
    assert changes.words(page) == Counter(
        ["income", "taxes", "joined", "cells", "profit", "margin", "loss", "the"]
    )


def test_words_are_counted_and_old_plain_text_works():
    assert changes.words("Cash CASH cash\nflow") == Counter(cash=3, flow=1)


@pytest.mark.parametrize(
    "page",
    [
        # A cell that closes itself hides nothing.
        '<tr><td style="display:none"/><td>seen</td></tr><p>also</p></td>',
        # An element that never closes hides nothing.
        '<p style="display:none">seen<p>also</p>',
        # Elements without an end, also with a stray closing tag later.
        '<br style="display:none">seen<br>also</br>',
        '<img style="display:none">seen also</img>',
        # Only the style hides.
        '<p title="display:none">seen also</p>',
        '<p style="mso-display:none">seen also</p>',
        "<p>seen</p> display:none <p>also</p>",
    ],
)
def test_what_does_not_hide(page):
    assert set(changes.words(page)) >= {"seen", "also"}


def test_hidden_elements_of_one_name_are_matched_with_their_own_end():
    page = (
        '<p style="display:none">open'
        '<p style="display:none">gone<p>inner</p>more</p>after'
        '<span style="display:none">a<span style="display:none">b</span>c</span> end'
    )
    assert changes.words(page) == Counter(["open", "after", "end"])


def test_a_tag_that_closes_itself_has_no_content():
    page = '<head/><script src="a"/>seen <script>var x;</script> also'
    assert changes.words(page) == Counter(["seen", "also"])
    inner = '<div style="display:none">gone<div/>more</div> seen'
    assert changes.words(inner) == Counter(["seen"])


def test_a_hidden_element_inside_a_word_does_not_split_it():
    assert changes.words('in<span style="display:none">x</span>come') == Counter(
        ["income"]
    )
    assert changes.words('one<div style="display:none">x</div>two') == Counter(
        ["one", "two"]
    )


def test_kept_and_alike_by_hand():
    now = Counter(cash=3, debt=1, growth=2)
    before = Counter(cash=1, debt=1, risk=4)
    # Two shared words of four. The dot product is 3 + 1, the lengths are 14 and 18.
    assert changes.kept(now, before) == 0.5
    assert changes.alike(now, before) == pytest.approx(4 / (14 * 18) ** 0.5)
    assert changes.kept(now, now) == 1 and changes.alike(now, now) == 1
    for measure in (changes.kept, changes.alike):
        with pytest.raises(ValueError, match="without words"):
            measure(now, Counter())


# Which report, and when.


def report(name, period, accepted, form="10-Q"):
    return {
        "accession": name,
        "period": str(period),
        "accepted": stamp(accepted),
        "form": form,
        "url": f"u/{name}",
    }


@pytest.mark.parametrize(
    ("apart", "found"), [(349, False), (350, True), (380, True), (381, False)]
)
def test_the_earlier_period_ended_about_a_year_before(apart, found):
    end = date(2020, 6, 30)
    now = report("now", end, date(2020, 8, 1))
    then = report("then", end - timedelta(days=apart), date(2019, 8, 1))
    assert (changes._earlier(now, [then, now]) is not None) == found


def test_the_earlier_report_is_the_closest_of_the_same_form():
    now = report("now", date(2023, 9, 30), date(2023, 10, 20))
    # A company with 53 weeks in a year ends its periods 371 days apart.
    long = report("long", date(2022, 9, 24), date(2022, 10, 20))
    annual = report("annual", date(2022, 9, 30), date(2022, 10, 1), "10-K")
    assert changes._earlier(now, [annual, long, now]) == long
    # 371 days are closer to a year than 352.
    short = report("short", date(2022, 10, 13), date(2022, 10, 25))
    assert changes._earlier(now, [short, long, now]) == long
    near = report("near", date(2022, 10, 3), date(2022, 10, 25))
    assert changes._earlier(now, [long, near, now]) == near
    # A report that was published later cannot be compared with.
    late = report("late", date(2022, 9, 30), date(2023, 11, 1))
    assert changes._earlier(now, [late, long, now]) == long


def test_the_first_filing_of_a_period_counts():
    end = date(2020, 6, 30)
    first = report("first", end, date(2020, 8, 1))
    again = report("again", end, date(2020, 9, 1))
    annual = report("annual", end, date(2020, 9, 2), "10-K")
    assert changes._first_filings([annual, again, first]) == [first, annual]


@pytest.mark.parametrize(
    ("accepted", "read_at"),
    [
        (stamp(date(2020, 6, 2), 8), date(2020, 6, 2)),
        (stamp(date(2020, 6, 2), 9, 15), date(2020, 6, 2)),
        (stamp(date(2020, 6, 2), 9, 16), date(2020, 6, 3)),
        (stamp(date(2020, 6, 2), 12), date(2020, 6, 3)),
        (stamp(date(2020, 6, 2), 17), date(2020, 6, 3)),
        (stamp(date(2020, 6, 6), 12), date(2020, 6, 8)),
    ],
)
def test_a_stock_is_bought_one_session_after_the_first_open(accepted, read_at):
    at = changes._moment(accepted, DAYS)
    # The row is the first open with time to read. The purchase is the next open.
    assert DAYS[at] == read_at
    bought = market_hours(DAYS[at + 1])[0]
    assert bought > datetime.fromisoformat(accepted) + timedelta(days=0, minutes=15)
    # The AI study and the earnings study count the same moment.
    frames = {"SPY": prices(1, spread=0.0005), "A": prices(2)}
    rows = [{"ticker": "A", "accepted": accepted}]
    assert earnings.events(rows, frames, DAYS, Counter())["at"].tolist() == [at]


def test_no_later_session_means_no_moment():
    assert changes._moment(stamp(DAYS[-2], 8), DAYS) == len(DAYS) - 2 + 0
    assert changes._moment(stamp(DAYS[-1], 8), DAYS) == len(DAYS) - 1
    assert changes._moment(stamp(DAYS[-1], 12), DAYS) is None


# The pace of requests.


class Clock:
    def __init__(self):
        self.now, self.slept = 100.0, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def test_requests_start_with_the_gap_and_wait_outside_the_lock(monkeypatch):
    clock, pace = Clock(), Pace()
    free = []
    monkeypatch.setattr(sec.time, "monotonic", clock.monotonic)

    def sleep(seconds):
        free.append(not pace._lock.locked())
        clock.sleep(seconds)

    monkeypatch.setattr(sec.time, "sleep", sleep)
    starts = []
    for _ in range(3):
        pace.wait()
        starts.append(clock.now)
    assert sec.PAUSE == 0.2 == pace.gap
    assert starts == pytest.approx([100.0, 100.2, 100.4]) and all(free)
    assert len(free) == 2
    # A pause longer than the gap costs nothing afterwards.
    clock.now = 200.0
    pace.wait()
    assert clock.now == 200.0


def test_threads_never_start_closer_together_than_the_gap():
    pace = Pace(0.02)
    starts = []
    real = pace._lock

    class Noted:
        def __enter__(self):
            real.acquire()

        def __exit__(self, *exc):
            # Under the lock: the start that this call has just granted, if any.
            start = pace._next - pace.gap
            if pace._next and start not in starts:
                starts.append(start)
            real.release()

    pace._lock = Noted()
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: pace.wait(), range(12)))
    assert len(starts) == 12
    assert min(np.diff(sorted(starts))) >= 0.02 - 1e-9


def test_a_paced_client_waits_for_the_pace_and_not_its_own_pause(monkeypatch):
    seen = []
    monkeypatch.setattr(sec.time, "sleep", lambda s: seen.append(("sleep", s)))
    monkeypatch.setattr(
        sec.requests.Session, "get", lambda s, url, timeout: Page("page")
    )

    class Spy:
        def wait(self):
            seen.append("pace")

    assert Edgar("a@b.c", pace=Spy()).document("u") == "page"
    assert seen == ["pace"]
    seen.clear()
    Edgar("a@b.c").document("u")
    assert seen == [("sleep", sec.PAUSE)]


# A made-up SEC.


YEARS = range(2015, 2020)
ENDS = [date(y, m, 28) for y in YEARS for m in (3, 6, 9, 12)]


def pages_of(kept_words):
    return "<p>" + " ".join(kept_words) + "</p>"


class Sec:
    """Each company has quarterly reports, an annual one each December, and pages that
    exchange a few words every time."""

    def __init__(self, names):
        self.names = list(names)
        self.asked, self.status, self.down = [], {}, False
        self.lock = threading.Lock()
        self.names_of = {}
        self.sic = {n: SIC[i % 4] for i, n in enumerate(self.names)}
        self.filings, self.texts = {}, {}
        for i, name in enumerate(self.names):
            rows = []
            for k, end in enumerate(ENDS):
                form = "10-K" if end.month == 12 else "10-Q"
                key = f"{name}-{k}"
                rows.append((form, key, stamp(end + timedelta(days=35)), str(end)))
                start = (k * (i % 5 + 1) * 10) % 1000
                self.texts[key] = pages_of(VOCABULARY[start : start + 600])
            self.filings[name] = rows

    def get(self, url):
        with self.lock:
            self.asked.append(url)
        if self.down:
            return Missing(503)
        if url in self.status:
            return Missing(self.status[url])
        if url in changes.KNOWN_REPORTS:
            return Page(pages_of(VOCABULARY[:600]))
        if any(url.endswith(f"CIK{cik:010d}.json") for cik in changes.KNOWN):
            return Page({"filings": {}})
        if url.endswith("company_tickers_exchange.json"):
            rows = [
                [i + 1, self.names_of.get(n, n), n, "NYSE"]
                for i, n in enumerate(self.names)
            ]
            return Page({"fields": ["cik", "name", "ticker", "exchange"], "data": rows})
        if found := re.search(r"CIK(\d{10})\.json", url):
            cik = int(found[1])
            if cik > len(self.names):
                return Missing(404)
            name = self.names[cik - 1]
            forms, keys, accepted, periods = zip(*self.filings[name], strict=True)
            recent = {
                "form": forms,
                "accessionNumber": keys,
                "acceptanceDateTime": accepted,
                "reportDate": periods,
                "items": [""] * len(keys),
                "primaryDocument": ["a.htm"] * len(keys),
            }
            return Page(
                {"sic": self.sic[name], "filings": {"recent": recent, "files": []}}
            )
        cik, key = re.search(r"/data/(\d+)/(.+)/a\.htm", url).groups()
        name = self.names[int(cik) - 1]
        return Page(self.texts[f"{name}-{key[len(name) :]}"])

    def page_of(self, name, k):
        """The address of one report. The fake's accessions lose their dash there."""
        cik = self.names.index(name) + 1
        return f"{sec.ARCHIVES}/data/{cik}/{name}{k}/a.htm"

    def company_page(self, name):
        cik = self.names.index(name) + 1
        return f"https://data.sec.gov/submissions/CIK{cik:010d}.json"

    def documents(self):
        return [u for u in self.asked if u.endswith("a.htm")]


def serve(monkeypatch, site):
    monkeypatch.setattr(sec.time, "sleep", lambda s: None)
    monkeypatch.setattr(
        sec.requests.Session, "get", lambda s, url, timeout: site.get(url)
    )


def client():
    return Edgar("a@b.c")


NAMES = [f"C{i:02d}" for i in range(12)]


@pytest.fixture(scope="module")
def small_world(tmp_path_factory):
    root = tmp_path_factory.mktemp("small")
    listed(root, NAMES)
    frames = {"SPY": prices(1, spread=0.0005)}
    frames |= {n: prices(10 + i) for i, n in enumerate(NAMES)}
    freeze(root, frames)
    changes._groups(root)
    return root


@pytest.fixture
def folder(small_world, tmp_path):
    root = tmp_path / "study"
    shutil.copytree(small_world, root)
    return root


def compare(root, **more):
    return changes.compare(root, edgar=client, **more)


def saved(root):
    return {p.name: p.read_bytes() for p in sorted((root / "reports").iterdir())}


def failures(root):
    path = root / "failures.json"
    return json.loads(path.read_text()) if path.exists() else {}


def rows_of(root, name):
    found = json.loads(changes._file(root, {"cik": NAMES.index(name) + 1}).read_text())
    return {r["accession"]: r for r in found["reports"]}


def test_every_report_from_2016_on_has_a_row(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    result = compare(folder)
    assert result == {
        "companies": 12,
        "finished": 12,
        "left": 0,
        "reports": 12 * 17,
        # The first one of 2016 has no report of 2014 to compare with.
        "scored": 12 * 16,
    }
    rows = rows_of(folder, "C01")
    # Accepted 35 days after the period, so the report for December 2015 is of 2016.
    assert len(rows) == 17 and rows["C01-3"]["why"] == "no report a year earlier"
    row = rows["C01-9"]
    assert row["earlier"] == "C01-5" and row["form"] == "10-Q"
    assert row["at"] == str(DAYS[changes._moment(row["accepted"], DAYS)])
    assert row["group"] == "large" and row["why"] is None
    assert row["words"] == row["words_before"] == 600
    start = [(k * 2 * 10) % 1000 for k in (9, 5)]
    shared = 600 - abs(start[0] - start[1])
    assert row["kept"] == pytest.approx(shared / (1200 - shared))
    # Each document once, though most are needed twice. 2015's are needed once.
    assert len(site.documents()) == len(set(site.documents())) == 12 * 20
    frame = changes.table(folder)
    assert list(frame.columns) == list(changes.COLUMNS)
    assert set(frame["ticker"]) == set(NAMES) and set(frame["cik"]) == set(range(1, 13))


def test_word_counts_are_forgotten_when_no_report_needs_them(folder, monkeypatch):
    serve(monkeypatch, Sec(NAMES[:1]))
    listed(folder, NAMES[:1])
    real, alive = changes.words, []
    import weakref

    peak = []

    class Words(Counter):
        pass

    def counted(page):
        found = Words(real(page))
        alive.append(weakref.ref(found))
        peak.append(sum(r() is not None for r in alive))
        return found

    monkeypatch.setattr(changes, "words", counted)
    compare(folder, workers=1)
    # A year of reports and the one in hand.
    assert max(peak) <= 6 < len(alive)


def test_stopping_and_continuing_gives_the_same_files(folder, monkeypatch, tmp_path):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    whole = tmp_path / "whole"
    shutil.copytree(folder, whole)
    compare(whole)
    site.asked.clear()
    started = iter(range(100))
    result = compare(folder, workers=2, until=lambda: next(started) >= 5)
    assert result["finished"] == 5 and result["left"] == 7
    assert len(saved(folder)) == 5
    with pytest.raises(ValueError, match="7 companies are left"):
        changes.measure(folder)
    assert compare(folder)["left"] == 0
    assert saved(folder) == saved(whole)
    assert len(site.asked) == len(set(site.asked))
    site.asked.clear()
    assert compare(folder)["left"] == 0 and not site.asked


def test_the_years_are_those_of_new_york(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    # Both are January 2016 in UTC. Only the second is in New York.
    site.filings["C01"] += [
        ("10-K", "C01-90", stamp(date(2015, 12, 31), 23), "2015-01-31"),
        ("10-K", "C01-91", stamp(date(2016, 1, 1), 12), "2015-02-28"),
    ]
    site.texts |= {"C01-90": site.texts["C01-0"], "C01-91": site.texts["C01-0"]}
    compare(folder)
    rows = rows_of(folder, "C01")
    assert "C01-91" in rows and "C01-90" not in rows


def test_a_page_given_up_before_is_not_asked_again(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    (folder / "failures.json").write_text(json.dumps({"C02-9": 3}))
    compare(folder)
    assert site.page_of("C02", 9) not in site.asked
    assert rows_of(folder, "C02")["C02-9"]["why"] == "does not load"


def test_the_group_at_the_moment_decides(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    before = rows_of_after(folder, site)
    # C03 trades little until the middle of 2017, and a lot from then on.
    turn = PLACE[date(2017, 7, 3)]
    frame = prices(13)
    frame.loc[INDEX[:turn], "Volume"] *= SMALL / LARGE
    frame.to_csv(folder / "prices" / "C03.csv")
    (folder / "groups.npz").unlink()
    shutil.rmtree(folder / "reports")
    after = rows_of_after(folder, site)
    changed = {k for k in after if after[k]["why"] != before[k]["why"]}
    assert changed == {k for k in after if after[k]["at"] < str(DAYS[turn + 32])}
    assert changed and len(changed) < len(after)
    for key in changed:
        assert after[key]["why"] == "small stock" and after[key]["kept"] is None
        assert after[key]["group"] == "small"


def rows_of_after(folder, site):
    compare(folder)
    return rows_of(folder, "C03")


def test_the_groups_are_computed_once_and_again_for_new_prices(folder, monkeypatch):
    serve(monkeypatch, Sec(NAMES))
    real, calls = crowd.panels, []
    monkeypatch.setattr(crowd, "panels", lambda *a: calls.append(1) or real(*a))
    compare(folder, until=lambda: True)
    assert not calls
    (folder / "prices" / "C11.csv").rename(folder / "C11.csv")
    assert compare(folder)["left"] == 0 and len(calls) == 1
    found = json.loads((folder / "reports" / "12.json").read_text())
    assert found["note"] == "no prices" and found["reports"] == []
    # The price came with a later download. The company is done again.
    (folder / "C11.csv").rename(folder / "prices" / "C11.csv")
    with pytest.raises(ValueError, match="1 companies are left"):
        changes.measure(folder)
    assert compare(folder)["reports"] == 12 * 17 and len(calls) == 2


def test_reasons_for_reports_without_a_score(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    # 499 different words are too few, 500 are enough.
    site.texts["C00-8"] = pages_of(VOCABULARY[:499])
    site.texts["C00-9"] = pages_of(VOCABULARY[:500])
    # No report of the year before for this one.
    site.filings["C01"] = [f for f in site.filings["C01"] if f[1] != "C01-5"]
    late = stamp(DAYS[-1], 12)
    site.filings["C02"].append(("10-Q", "C02-99", late, "2023-06-30"))
    # A corrected version is never used.
    site.filings["C02"].append(
        ("10-Q/A", "C02-98", stamp(date(2016, 4, 1)), "2015-03-28")
    )
    site.status[site.page_of("C03", 6)] = 404
    compare(folder)
    first = rows_of(folder, "C00")
    assert first["C00-8"]["why"] == "too short" and first["C00-8"]["words"] == 499
    assert first["C00-12"]["why"] == "too short"
    assert first["C00-12"]["words_before"] == 499
    assert first["C00-9"]["why"] is None and first["C00-9"]["words"] == 500
    assert rows_of(folder, "C01")["C01-9"]["why"] == "no report a year earlier"
    assert rows_of(folder, "C02")["C02-99"]["why"] == "not over yet"
    assert rows_of(folder, "C02")["C02-99"]["at"] is None
    assert rows_of(folder, "C02")["C02-4"]["earlier"] == "C02-0"
    third = rows_of(folder, "C03")
    # The missing page is itself a report, and the earlier one of the next year.
    assert third["C03-6"]["why"] == third["C03-10"]["why"] == "does not load"
    assert third["C03-14"]["why"] is None
    frame = changes.table(folder)
    assert (frame["why"].notna() == frame["kept"].isna()).all()
    assert not failures(folder), "A 404 is final at once."


def test_funds_and_unknown_companies_are_noted(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    rows = [json.loads(x) for x in (folder / "companies.jsonl").open()]
    rows[0]["name"] = "Gold ETF"
    (folder / "companies.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    site.status[site.company_page("C01")] = 404
    compare(folder)
    notes = [json.loads((folder / "reports" / f"{i}.json").read_text()) for i in (1, 2)]
    assert [n["note"] for n in notes] == ["fund", "not found"]
    assert not any("/data/1/" in u or "/data/2/" in u for u in site.documents())
    assert changes.table(folder)["ticker"].nunique() == 10


def test_one_bad_page_is_given_up_in_the_third_run(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    page = site.page_of("C02", 9)
    site.status[page] = 503
    for run in (1, 2):
        assert compare(folder)["left"] == 1
        assert failures(folder) == {"C02-9": run}
    assert compare(folder)["left"] == 0
    assert failures(folder) == {"C02-9": 3}
    rows = rows_of(folder, "C02")
    assert rows["C02-9"]["why"] == rows["C02-13"]["why"] == "does not load"
    assert rows["C02-17"]["why"] is None
    # Five tries for one request, in each of three runs.
    assert site.asked.count(page) == 15


def test_many_bad_pages_of_one_company_take_three_runs(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    # Ten reports without their text, and others that work.
    bad = [f"C02-{k}" for k in (4, 5, 6, 7, 9, 11, 13, 15, 17, 19)]
    for key in bad:
        site.texts[key] = "<p>See the attachment.</p>"
    for run in (1, 2):
        assert compare(folder)["left"] == 1
        assert failures(folder) == dict.fromkeys(bad, run)
    assert compare(folder)["left"] == 0
    rows = rows_of(folder, "C02")
    assert all(rows[key]["why"] == "does not load" for key in bad)
    # A report is scored when it and the one a year earlier both work.
    assert rows["C02-8"]["why"] == "does not load"
    for key in ("C02-12", "C02-14", "C02-16", "C02-18"):
        assert rows[key]["why"] is None and rows[key]["kept"] is not None
    # Each bad page is asked for once a run.
    assert [site.asked.count(site.page_of("C02", int(k[4:]))) for k in bad] == [3] * 10


def test_a_company_with_bad_pages_stops_when_the_time_is_over(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    bad = [f"C02-{k}" for k in (4, 5, 6)]
    for key in bad:
        site.texts[key] = "<p>See the attachment.</p>"
    slow = {"over": False}
    ask = changes._check_server

    def checked(*given):
        ask(*given)
        slow["over"] = True

    monkeypatch.setattr(changes, "_check_server", checked)

    def run():
        slow["over"] = False
        return compare(folder, workers=1, until=lambda: slow["over"])

    # Each run has time for one failed page, and none of them loses its count.
    seen = []
    while run()["left"]:
        seen.append(sum(failures(folder).values()))
        assert len(seen) < 30
    assert seen == list(range(1, len(seen) + 1))
    assert failures(folder) == dict.fromkeys(bad, 3)
    clean = rows_of(folder, "C02")
    assert all(clean[key]["why"] == "does not load" for key in bad)
    assert clean["C02-14"]["why"] is None


def test_a_server_that_answers_does_not_hide_a_broken_company_page(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    site.status[site.company_page("C02")] = 500
    for _ in range(3):
        compare(folder)
    found = json.loads((folder / "reports" / "3.json").read_text())
    assert found["note"] == "does not load" and failures(folder) == {"cik:3": 3}


def test_many_broken_pages_do_not_block_the_study(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    for name in NAMES[:7]:
        site.status[site.page_of(name, 9)] = 503
    assert compare(folder, workers=3)["finished"] == 5
    assert compare(folder, workers=3)["finished"] == 5
    assert compare(folder, workers=3)["left"] == 0
    assert failures(folder) == {f"{n}-9": 3 for n in NAMES[:7]}


@pytest.mark.parametrize("dead", ["all", "data.sec.gov"])
def test_a_dead_server_counts_nothing(folder, monkeypatch, tmp_path, dead):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    clean = tmp_path / "clean"
    shutil.copytree(folder, clean)
    compare(clean)
    # A count from before stays as it is.
    (folder / "failures.json").write_text(json.dumps({"cik:5": 2}))
    if dead == "all":
        site.down = True
    else:
        for name in NAMES:
            site.status[site.company_page(name)] = 503
        # The largest filers, which the check asks for.
        for cik in changes.KNOWN:
            url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
            site.status[url] = 503
    for _ in range(4):
        with pytest.raises(RuntimeError, match="does not answer"):
            compare(folder, workers=2)
    assert failures(folder) == {"cik:5": 2} and not saved(folder)
    site.down, site.status = False, {}
    assert compare(folder)["left"] == 0
    assert saved(folder) == saved(clean)


def test_the_server_dies_late_and_finished_companies_stay(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    # C00 has a page that would be given up now, C01 works, C02 meets a dead server.
    (folder / "failures.json").write_text(json.dumps({"C00-9": 2}))
    site.status[site.page_of("C00", 9)] = 503
    real = site.get

    def get(url):
        if url == site.company_page("C02"):
            site.down = True
        return real(url)

    site.get = get
    with pytest.raises(RuntimeError, match="does not answer"):
        compare(folder, workers=1)
    assert list(saved(folder)) == ["2.json"] and failures(folder) == {"C00-9": 2}


@pytest.mark.parametrize("status", [403, 410, 520])
def test_a_page_with_any_other_status_is_given_up(folder, monkeypatch, status):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    site.status[site.page_of("C02", 9)] = status
    assert compare(folder, workers=1)["left"] == 1
    assert failures(folder) == {"C02-9": 1} and len(saved(folder)) == 11
    compare(folder)
    assert compare(folder)["left"] == 0
    assert rows_of(folder, "C02")["C02-9"]["why"] == "does not load"


@pytest.mark.parametrize(
    "body",
    [
        {"sic": "2834"},
        {"filings": {"recent": {}, "files": []}},
        {"filings": None},
        ["a list"],
        "<html>Too many requests.</html>",
    ],
)
def test_a_company_page_that_cannot_be_read_is_given_up(folder, monkeypatch, body):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    real = site.get
    site.get = lambda url: Page(body) if url == site.company_page("C02") else real(url)
    for _ in range(3):
        compare(folder)
    found = json.loads((folder / "reports" / "3.json").read_text())
    assert found["note"] == "does not load" and failures(folder) == {"cik:3": 3}
    assert len(saved(folder)) == 12


def test_a_server_that_forbids_everything_counts_nothing(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    site.get = lambda url: Missing(403)
    with pytest.raises(RuntimeError, match="does not answer"):
        compare(folder)
    assert not saved(folder) and not failures(folder)


@pytest.mark.parametrize("name", ["is_fund", "words"])
def test_an_error_in_our_own_code_stops_the_run(folder, monkeypatch, name):
    serve(monkeypatch, Sec(NAMES))

    def broken(*args):
        raise KeyError("ours")

    monkeypatch.setattr(changes, name, broken)
    with pytest.raises(KeyError, match="ours"):
        compare(folder)
    assert not saved(folder) and not failures(folder)


@pytest.mark.parametrize("page", ["", pages_of(VOCABULARY[:299])])
def test_a_page_without_a_report_is_a_failed_page(folder, monkeypatch, page):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    site.texts["C02-9"] = page
    assert compare(folder)["left"] == 1 and failures(folder) == {"C02-9": 1}
    compare(folder)
    assert compare(folder)["left"] == 0
    row = rows_of(folder, "C02")["C02-9"]
    assert row["why"] == "does not load" and row["words"] is None


def test_the_shortest_report(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    site.texts["C02-9"] = pages_of(VOCABULARY[: changes.NO_REPORT])
    assert compare(folder)["left"] == 0 and not failures(folder)
    assert rows_of(folder, "C02")["C02-9"]["why"] == "too short"
    assert changes.NO_REPORT == 300


def test_a_notice_for_every_report_counts_nothing(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    real = site.get
    # The SEC's own notices have up to 184 different words.
    notice = Page(pages_of(VOCABULARY[:184]))
    site.get = lambda url: notice if "/Archives/" in url else real(url)
    with pytest.raises(RuntimeError, match="does not answer"):
        compare(folder)
    assert not saved(folder) and not failures(folder)


def test_a_dead_archive_loses_no_report(folder, monkeypatch, tmp_path):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    clean = tmp_path / "clean"
    shutil.copytree(folder, clean)
    compare(clean)
    real = site.get
    site.get = lambda url: Missing(503) if "/Archives/" in url else real(url)
    for _ in range(4):
        with pytest.raises(RuntimeError, match="does not answer"):
            compare(folder)
    assert not saved(folder) and not failures(folder)
    site.get = real
    assert compare(folder)["left"] == 0
    assert saved(folder) == saved(clean)


@pytest.mark.parametrize("number", [0, 1])
def test_the_known_page_is_never_the_one_that_failed(monkeypatch, number):
    asked = []

    class Client:
        def document(self, url):
            asked.append(url)
            return pages_of(VOCABULARY[: changes.NO_REPORT])

        def about(self, cik):
            asked.append(cik)
            return {"filings": {}}

    failed = changes.KNOWN_REPORTS[number]
    changes._check_server(Client(), "a-report", failed)
    changes._check_server(Client(), f"cik:{changes.KNOWN[number]}", None)
    assert asked == [changes.KNOWN_REPORTS[1 - number], changes.KNOWN[1 - number]]


def test_each_thread_gets_its_own_client(folder, monkeypatch):
    serve(monkeypatch, Sec(NAMES))
    made = []
    changes.compare(
        folder,
        workers=3,
        edgar=lambda: made.append(threading.get_ident()) or client(),
    )
    assert len(made) == len(set(made)) <= 3


def test_comparing_needs_finished_prices(folder):
    (folder / "priced.json").unlink()
    with pytest.raises(ValueError, match="changes-prices"):
        compare(folder)
    with pytest.raises(ValueError, match="changes-prices"):
        changes.measure(folder)
    with pytest.raises(ValueError, match="changes-collect"):
        compare(folder / "empty")


def test_archive_pages_and_rows_without_a_document_or_period(monkeypatch):
    def part(*rows):
        keys = ("form", "accessionNumber", "acceptanceDateTime", "reportDate")
        found = {k: [r[i] for r in rows] for i, k in enumerate(keys)}
        return found | {"primaryDocument": [r[4] for r in rows]}

    old = part(("10-Q", "0-1", "t1", "2015-03-31", "old.htm"))
    recent = part(
        ("10-K", "0-2", "t2", "2020-12-31", "k.htm"),
        ("10-K/A", "0-3", "t3", "2020-12-31", "a.htm"),
        ("10-Q", "0-4", "t4", "", "q.htm"),
        ("10-Q", "0-5", "t5", "2020-03-31", ""),
        ("8-K", "0-6", "t6", "2020-03-31", "e.htm"),
    )
    serve(monkeypatch, type("S", (), {"get": staticmethod(lambda url: Page(old))})())
    page = {"filings": {"recent": recent, "files": [{"name": "old.json"}]}}
    found = list(client().reports(7, changes.FORMS, page))
    assert found[0] == {
        "accession": "0-2",
        "form": "10-K",
        "accepted": "t2",
        "period": "2020-12-31",
        "url": "https://www.sec.gov/Archives/edgar/data/7/02/k.htm",
    }
    assert [f["accession"] for f in found] == ["0-2", "0-1"]


# The list and the prices.


def test_the_list_is_saved_once(tmp_path, monkeypatch):
    site = Sec(["AAA", "BBB"])
    serve(monkeypatch, site)
    real = site.get

    def get(url):
        page = real(url)
        if url.endswith("exchange.json"):
            body = page.json()
            body["data"].append([3, "Off Co", "OFF", "OTC"])
            return Page(body)
        return page

    site.get = get
    with pytest.raises(ValueError, match="Not on the SEC's list"):
        changes.collect(client(), tmp_path, only=["OFF"])
    assert not (tmp_path / "companies.jsonl").exists()
    assert changes.collect(client(), tmp_path) == {"companies": 2, "only": None}
    first = (tmp_path / "companies.jsonl").read_text()
    assert json.loads(first.splitlines()[0]) == {
        "cik": 1,
        "ticker": "AAA",
        "name": "AAA",
    }
    site.names, site.asked = ["CCC"], []
    assert changes.collect(client(), tmp_path)["companies"] == 2
    assert not site.asked and (tmp_path / "companies.jsonl").read_text() == first
    with pytest.raises(ValueError, match="another list"):
        changes.collect(client(), tmp_path, only=["AAA"])


def test_some_tickers_only(tmp_path, monkeypatch):
    serve(monkeypatch, Sec(["AAA", "BBB"]))
    assert changes.collect(client(), tmp_path, only=["BBB"])["companies"] == 1
    assert changes.collect(client(), tmp_path, only=["BBB"])["only"] == ["BBB"]
    with pytest.raises(ValueError, match="another list"):
        changes.collect(client(), tmp_path)


def test_prices_cover_every_listed_stock_that_ever_traded_enough(tmp_path, monkeypatch):
    listed(tmp_path, ["AAA", "THIN", "EDGE", "GONE"])
    frames = {"SPY": prices(1), "AAA": prices(2), "THIN": prices(3, 9.99e6)}
    frames["EDGE"] = prices(4).assign(Close=100.0, Volume=1e5)
    asked = []

    def download(symbols, sessions):
        asked.append((tuple(symbols), sessions))
        return {s: frames[s] for s in symbols if s in frames}

    monkeypatch.setattr(earnings, "download", download)
    report = changes.save_prices(tmp_path, clock=CLOCK)
    assert report == {"saved": 4, "missing": ["GONE"]}
    assert sorted(p.stem for p in (tmp_path / "prices").iterdir()) == [
        "AAA",
        "EDGE",
        "SPY",
    ]
    assert asked[0][1][0] == date(2014, 10, 1) and asked[0][1][-1] == DAYS[-1]
    assert (tmp_path / "priced.json").exists()

    def broken(symbols, sessions):
        raise OSError("no network")

    monkeypatch.setattr(earnings, "download", broken)
    with pytest.raises(OSError):
        changes.save_prices(tmp_path, clock=CLOCK)
    assert not (tmp_path / "priced.json").exists()


# Measuring.


def test_the_market_on_the_list_does_not_block_the_study(tmp_path, monkeypatch):
    names = ["SPY", *NAMES[:3]]
    serve(monkeypatch, Sec(names))
    frames = {n: prices(10 + i) for i, n in enumerate(names)}
    frames["SPY"] = prices(1, spread=0.0005)
    monkeypatch.setattr(
        earnings, "download", lambda symbols, days: {s: frames[s] for s in symbols}
    )
    changes.collect(client(), tmp_path)
    changes.save_prices(tmp_path, clock=CLOCK)
    assert compare(tmp_path)["left"] == 0
    report = changes.measure(tmp_path)
    assert report["companies"] == 4 and report["company_notes"] == {"no prices": 1}
    assert report["unreadable"]["of_companies"] == 3


def rows_for_reading(reasons):
    return pd.DataFrame(
        {"group": "large", "earlier": "a", "why": pd.Series(reasons, dtype=object)}
    )


@pytest.mark.parametrize("reason", ["too short", "does not load"])
def test_more_than_two_in_a_hundred_unreadable_reports_stop_it(reason):
    company = [{"ticker": "A", "note": None}]
    two = rows_for_reading([reason] * 2 + [None] * 98)
    # Rows that are not compared take no part.
    others = two.assign(group="small"), two.assign(earlier=None)
    found = changes._unreadable(pd.concat([two, *others]), company, {"A"})
    assert (found["reports"], found["of_reports"]) == (2, 100)
    three = rows_for_reading([reason] * 3 + [None] * 97)
    with pytest.raises(ValueError, match="3 of 100 reports have no usable text"):
        changes._unreadable(three, company, {"A"})


@pytest.mark.parametrize("note", ["does not load", "not found"])
def test_more_than_two_in_a_hundred_unreadable_companies_stop_it(note):
    listed = [{"ticker": str(i), "note": note if i < 2 else None} for i in range(100)]
    # A company without prices is not counted.
    listed.append({"ticker": "none", "note": note})
    priced = {str(i) for i in range(100)}
    found = changes._unreadable(rows_for_reading([]), listed, priced)
    assert (found["companies"], found["of_companies"]) == (2, 100)
    listed[2]["note"] = note
    with pytest.raises(ValueError, match="3 of 100 companies have no usable page"):
        changes._unreadable(rows_for_reading([]), listed, priced)


def test_bad_texts_are_refused_before_any_return_is_read(folder, monkeypatch):
    site = Sec(NAMES)
    serve(monkeypatch, site)
    for k in range(4, 12):
        site.texts[f"C02-{k}"] = pages_of(VOCABULARY[:400])
    compare(folder)
    monkeypatch.setattr(crowd, "panels", None)
    monkeypatch.setattr(bench, "judge", None)
    with pytest.raises(ValueError, match="of 192 reports have no usable text"):
        changes.measure(folder)
    assert not (folder / "result.json").exists()


def test_places_by_form_and_quarter_by_hand():
    reports = pd.DataFrame(
        {
            "form": ["10-Q"] * 4 + ["10-K"] * 2 + ["10-Q"],
            "quarter": ["a"] * 6 + ["b"],
            "kept": [0.9, 0.5, 0.5, 0.1, 0.3, 0.2, 0.4],
        }
    )
    assert changes._places(reports, "kept").tolist() == [
        0.875,
        0.5,
        0.5,
        0.125,
        0.75,
        0.25,
        0.5,
    ]


def test_the_later_period_counts_when_two_reports_share_a_moment():
    reports = pd.DataFrame(
        {
            "ticker": ["A", "A", "A", "B"],
            "at": [5, 5, 6, 5],
            "period": ["2020-03-31", "2019-12-31", "2019-09-30", "2019-12-31"],
            "p": [0.1, 0.2, 0.3, 0.4],
        }
    )
    found = changes._signals(reports, "p")
    keys = zip(found["ticker"], found["at"], strict=True)
    assert dict(zip(keys, found["score"], strict=True)) == {
        ("A", 5): 0.1,
        ("A", 6): 0.3,
        ("B", 5): 0.4,
    }


@pytest.mark.parametrize(
    ("main", "others", "verdict"),
    [
        ("pass", (0.1, 0.1, 0.1), "pass"),
        ("pass", (0.0, 5.0, 5.0), "inconclusive"),
        ("pass", (5.0, -1.0, 5.0), "inconclusive"),
        ("pass", (5.0, 5.0, None), "inconclusive"),
        ("fail", (5.0, 5.0, 5.0), "fail"),
        ("inconclusive", (5.0, 5.0, 5.0), "inconclusive"),
        ("too few events", (5.0, 5.0, 5.0), "inconclusive"),
    ],
)
def test_the_verdict(main, others, verdict):
    found = [{"main_bp": x} for x in others]
    assert changes._verdict({"verdict": main}, *found) == verdict


# 160 stocks, one report each quarter, so that no holding period overlaps the next.
COUNT = 160
STOCKS = [f"S{i:03d}" for i in range(COUNT)]
QUARTERS = 30
FIRST_ROW = PLACE[date(2016, 1, 11)]


# No holding period ends after this row, except those that are not over at all.
QUIET_FROM = len(DAYS) - 40


def moments(count=COUNT):
    for k in range(QUARTERS):
        for i in range(count):
            at = FIRST_ROW + 63 * k + i % 60
            if at + 1 < len(DAYS) and not QUIET_FROM < at + 63 < len(DAYS):
                yield i, k, at


@pytest.fixture(scope="module")
def base_frames():
    frames = {"SPY": prices(1, spread=0.0005)}
    for i, name in enumerate(STOCKS):
        # Some small stocks, which take no part.
        size = SMALL if i % 12 == 11 else MIDDLE if i % 2 else LARGE
        # Little noise, so that a planted edge of zero shows as such.
        frames[name] = prices(100 + i, size, spread=0.003)
    return frames


def world(root, base, edge=lambda day: 0.0008, count=COUNT):
    """Stocks whose report kept more words earn more in the 63 sessions they are held.

    `edge` gives the daily gain of the best report over an average one, by day.
    """
    rng = np.random.default_rng(3)
    quality = rng.random((COUNT, QUARTERS))
    stocks = STOCKS[:count]
    steps = np.zeros((count, len(DAYS)))
    found = {name: [] for name in stocks}
    for i, k, at in moments(count):
        day = DAYS[at - 1]
        steps[i, at + 1 : at + 64] += 2 * edge(DAYS[at]) * (quality[i, k] - 0.5)
        score = quality[i, k]
        small = i % 12 == 11
        found[STOCKS[i]].append(
            {
                "accession": f"{i}-{k}",
                "earlier": None,
                "form": "10-K" if k % 4 == 3 else "10-Q",
                "accepted": stamp(day),
                "period": str(day - timedelta(days=35)),
                "at": str(DAYS[at]),
                "group": "small" if small else "large",
                "kept": None if small else score,
                "alike": None if small else 1 - score,
                "words": None if small else 600,
                "words_before": None if small else 600,
                "why": "small stock" if small else None,
            }
        )
    frames = {"SPY": base["SPY"]} | {
        name: drifted(base[name], steps[i]) for i, name in enumerate(stocks)
    }
    listed(root, stocks)
    freeze(root, frames)
    (root / "reports").mkdir()
    for i, name in enumerate(stocks):
        company = {"cik": i + 1, "ticker": name, "name": name, "note": None}
        changes._save(root, company | {"sic": SIC[i % 4], "reports": found[name]})
    return root


def cheaper(patch):
    """Fewer draws, and a comparison with similar stocks among fewer of them."""
    patch.setattr(changes, "DRAWS", 200)
    patch.setattr(bench, "STOCKS_LEAST", 100)


@pytest.fixture(autouse=True)
def cheap(monkeypatch):
    cheaper(monkeypatch)


# The slow parts of the planted world, for tests that leave its prices as they are.
CACHED = {}


@pytest.fixture(scope="module")
def planted(tmp_path_factory, base_frames):
    root = world(tmp_path_factory.mktemp("planted"), base_frames)
    real_panels, real_neutral = crowd.panels, bench.neutral

    def panels(*args):
        found = real_panels(*args)
        CACHED["panels"] = dict(found)
        return found

    def neutral(*args):
        CACHED["neutral"] = real_neutral(*args)
        return CACHED["neutral"]

    with pytest.MonkeyPatch.context() as patch:
        cheaper(patch)
        patch.setattr(crowd, "panels", panels)
        patch.setattr(bench, "neutral", neutral)
        report = changes.measure(root)
    return root, report


def same_prices(monkeypatch):
    monkeypatch.setattr(crowd, "panels", lambda *a: dict(CACHED["panels"]))
    monkeypatch.setattr(bench, "neutral", lambda *a: CACHED["neutral"])


def copied(planted, tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(planted[0], root)
    (root / "result.json").unlink()
    return root


def test_a_planted_link_passes_and_is_reported(planted):
    root, report = planted
    assert report["verdict"] == "pass"
    assert report["main"]["main_bp"] > 200 and report["plain"]["main_bp"] > 200
    assert report["before_2021"]["main_bp"] > 0 and report["from_2021"]["main_bp"] > 0
    second = report["secondary"]
    assert second["annual"]["events"] < second["quarterly"]["events"]
    seen = [j["events"] + sum(j["dropped"].values()) for j in second.values()]
    assert seen[0] + seen[1] == seen[2] == seen[3]
    assert second["21_sessions"]["main_bp"] < report["main"]["main_bp"] / 2
    # The second measure was planted the wrong way round.
    assert second["alike"]["main_bp"] < -200
    assert set(report["main"]["by_group"]) == {"large", "middle", "small"}
    assert report["main"]["by_group"]["small"]["events"] == 0
    assert report["companies"] == COUNT and report["company_notes"] == {}
    everything = list(moments())
    assert report["reports"] == len(everything)
    small = sum(i % 12 == 11 for i, _, _ in everything)
    assert report["reasons"] == {"small stock": small}
    assert report["scored"] == len(everything) - small
    over = sum(at + 63 < len(DAYS) for i, _, at in everything if i % 12 != 11)
    assert report["scored_but_not_over"] == report["scored"] - over > 0
    main = report["main"]
    assert main["events"] + sum(main["dropped"].values()) == over
    assert report["tries"] == bench.ATTEMPTS
    assert report["lucky_chance"] == round(1 - 0.975**bench.ATTEMPTS, 4)
    assert set(report["median_kept"]) == {"10-K", "10-Q"}
    assert 0.4 < report["median_kept"]["10-Q"]["2017"] < 0.6
    assert report["first_report"] < "2016-03" and report["last_report"] < "2023-07"
    frame = pd.read_csv(root / "reports.csv.gz")
    assert len(frame) == report["reports"]
    assert list(frame.columns) == list(changes.COLUMNS)


def test_measuring_twice_gives_the_same(planted, tmp_path, monkeypatch):
    root, report = planted
    monkeypatch.setattr(bench, "judge", None)
    assert changes.measure(root) == report
    changed = tmp_path / "changed"
    shutil.copytree(root, changed)
    for path in (changed / "prices" / "S000.csv", changed / "reports" / "1.json"):
        content = path.read_bytes()
        path.write_bytes(content + b"\n")
        with pytest.raises(ValueError, match="inputs changed"):
            changes.measure(changed)
        path.write_bytes(content)


def test_shuffled_scores_do_not_pass(planted, tmp_path, monkeypatch):
    root = copied(planted, tmp_path)
    paths = sorted((root / "reports").iterdir())
    companies = [json.loads(path.read_text()) for path in paths]
    rows = [r for c in companies for r in c["reports"] if r["kept"] is not None]
    order = np.random.default_rng(8).permutation([r["kept"] for r in rows])
    for row, score in zip(rows, order, strict=True):
        row["kept"] = float(score)
    for company in companies:
        changes._save(root, company)
    same_prices(monkeypatch)
    report = changes.measure(root)
    assert report["verdict"] != "pass"
    assert abs(report["main"]["main_bp"]) < 150


@pytest.fixture
def as_is(monkeypatch):
    """Skip the slow comparison with similar stocks where it plays no part."""
    monkeypatch.setattr(bench, "neutral", lambda data, *a: data)


def test_an_edge_that_only_worked_long_ago_is_inconclusive(
    base_frames, tmp_path, as_is
):
    # Afterwards the link turns a little against the rule.
    edge = lambda day: 0.0016 if day < date(2020, 10, 1) else -0.00005  # noqa: E731
    report = changes.measure(world(tmp_path, base_frames, edge, count=120))
    assert report["main"]["verdict"] == "pass"
    assert report["before_2021"]["main_bp"] > 0 > report["from_2021"]["main_bp"]
    assert report["verdict"] == "inconclusive"


def test_an_edge_with_the_wrong_sign_is_not_a_pass(base_frames, tmp_path, as_is):
    edge = lambda day: -0.0008  # noqa: E731
    report = changes.measure(world(tmp_path, base_frames, edge, count=120))
    assert report["main"]["main_bp"] < -200 and report["verdict"] == "fail"


def test_every_judge_gets_the_registered_plan_and_numbers(
    planted, tmp_path, monkeypatch
):
    root = copied(planted, tmp_path)
    path = root / "reports" / "1.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"note": "fund"}))
    seen, similar = [], []

    monkeypatch.setattr(crowd, "panels", lambda *a: dict(CACHED["panels"]))

    def neutral(data, frames, index, sectors):
        similar.append((data, sectors, dict(data)))
        return similar[-1][2]

    def judge(signals, data, index, plan, *, draws):
        seen.append((signals, data, plan, draws))
        return {"verdict": "pass", "main_bp": 1.0}

    monkeypatch.setattr(bench, "neutral", neutral)
    monkeypatch.setattr(bench, "judge", judge)
    changes.measure(root)
    [(data, sectors, numbers)] = similar
    main, plain, before, since, annual, quarterly, soon, alike = seen
    assert main[2] == bench.Plan("ranking", horizon=63) and main[3] == 200
    assert soon[2] == bench.Plan("ranking", horizon=21)
    for other in (plain, before, since, annual, quarterly, alike):
        assert other[2] == main[2]
    assert plain[1] is data
    assert all(x[1] is numbers for x in (main, before, since, annual, soon, alike))
    # Small stocks are not there to be compared with.
    small = list(data["names"]).index("S011")
    assert np.isnan(data["dollars"][:, small]).all()
    # A fund is not a similar company.
    assert np.isnan(data["dollars"][:, 0]).all()
    assert not np.isnan(data["dollars"][:, 1]).all()
    assert np.nanmin(data["dollars"]) >= changes.FLOOR
    assert len(set(sectors.values())) == 4
    split = changes.earnings.SPLIT
    assert DAYS[before[0]["at"].max() - 1] < split <= DAYS[since[0]["at"].min() - 1]
    assert len(before[0]) + len(since[0]) == len(main[0])
    np.testing.assert_allclose(
        alike[0]["score"].mean() + main[0]["score"].mean(), 1, atol=1e-3
    )
    assert changes.DRAWS == 200


def test_the_registered_number_of_draws():
    source = (changes.Path(changes.__file__)).read_text()
    assert "\nDRAWS = 5000\n" in source


def test_nothing_after_the_holding_period_changes_the_result(planted, tmp_path):
    root = copied(planted, tmp_path)
    end = QUIET_FROM
    assert max(at + 63 for _, _, at in moments() if at + 63 < len(DAYS)) <= end
    for path in (root / "prices").glob("*.csv"):
        frame = pd.read_csv(path, index_col=0, parse_dates=True)
        later = frame.index > INDEX[end]
        assert later.sum() > 20
        frame.loc[later, earnings.PRICES] *= 1.8
        frame.loc[later, "Volume"] = 3.0
        frame.to_csv(path)
    second = changes.measure(root)
    first = dict(planted[1])
    assert second.pop("inputs") != first.pop("inputs")
    assert second == first


# Commands.


@pytest.mark.parametrize(
    ("command", "function", "more"),
    [
        ("changes-collect", "collect", ["--only", "AAA"]),
        ("changes-prices", "save_prices", []),
        ("changes-compare", "compare", []),
        ("changes-measure", "measure", []),
    ],
)
def test_commands(tmp_path, monkeypatch, capsys, command, function, more):
    seen = []
    monkeypatch.setenv("SEC_CONTACT", "a@b.c")
    monkeypatch.setattr(changes, function, lambda *a, **k: seen.append((a, k)) or {})
    monkeypatch.setattr(sys, "argv", ["events", str(tmp_path), command, *more])
    cli.main()
    [(args, options)] = seen
    assert args[-1] == tmp_path and capsys.readouterr().out == "{}\n"
    assert not (tmp_path / "result.json").exists()
    if command == "changes-collect":
        assert options == {"only": ["AAA"]}
    if command == "changes-compare":
        one, two = options["edgar"](), options["edgar"]()
        assert one is not two and one.pace is two.pace
        assert one.pace.gap == sec.PAUSE
