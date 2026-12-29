"""World news through a map of foreign sales: a made-up table and made-up prices."""

import gzip
import hashlib
import io
import json
import shutil
import sys
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from test_fair import LARGE, prices

from archer.data.daily import completed_sessions
from archer.events import __main__ as cli
from archer.events import bench, earnings, fair, foreign
from archer.events.edgar import available
from archer.sessions import market_hours

NOW = datetime(2018, 7, 20, 22, tzinfo=UTC)
CLOCK = lambda: NOW  # noqa: E731
DAYS = completed_sessions(foreign.PRICES_FROM, NOW)[:-5]
INDEX = pd.DatetimeIndex(DAYS)
COLUMNS = (
    "cik,company,adsh,form,fiscal_year,period_end,axis,member,member_words,kind,iso3,"
    "state_table,nested,revenue_musd,filing_revenue_musd"
).split(",")


def row(adsh, kind, sold, *, words="", iso3="", nested="", total=100.0, cik=1):
    values = {
        "cik": cik,
        "adsh": adsh,
        "member_words": words,
        "kind": kind,
        "iso3": iso3,
        "nested": nested,
        "revenue_musd": sold,
        "filing_revenue_musd": total,
    }
    return [values.get(name, "") for name in COLUMNS]


def table(rows):
    text = pd.DataFrame(rows, columns=COLUMNS).to_csv(index=False)
    return text.encode()


def read(rows):
    return pd.read_csv(io.BytesIO(table(rows)))


# Where a row of the table lies.

HOME, UNKNOWN, ABROAD = {"home": 1.0}, {"unknown": 1.0}, {"VEU": 1.0}


@pytest.mark.parametrize(
    ("words", "beside_home", "where"),
    [
        ("Europe", True, {"VGK": 1.0}),
        ("Europe Middle East And Africa", True, {"VGK": 1.0}),
        ("EMEA", False, {"VGK": 1.0}),
        ("Middle East And Africa", True, {"VWO": 1.0}),
        ("Asia Pacific", True, {"VPL": 0.5, "AAXJ": 0.5}),
        ("Rest Of Asia", True, {"AAXJ": 1.0}),
        (
            "Latin America And Asia Pacific",
            True,
            {"ILF": 0.5, "VPL": 0.25, "AAXJ": 0.25},
        ),
        ("Middle East And Asia", True, {"VWO": 0.5, "AAXJ": 0.5}),
        ("Central And South America", True, {"ILF": 1.0}),
        ("North America", False, HOME),
        ("Americas", False, HOME),
        ("Americas", True, {"EWC": 0.5, "ILF": 0.5}),
        ("North America", True, {"EWC": 1.0}),
        # Without a row for the US, half of such a name is at home.
        ("Americas And Europe", False, {"home": 0.5, "VGK": 0.5}),
        ("Americas And Europe", True, {"EWC": 0.25, "ILF": 0.25, "VGK": 0.5}),
        ("North And South America", False, HOME),
        ("Rest Of Northand South America", True, {"EWC": 0.5, "ILF": 0.5}),
        ("Other America", True, {"EWC": 0.5, "ILF": 0.5}),
        ("Western Hemisphere Excluding US", True, {"EWC": 0.5, "ILF": 0.5}),
        ("Canada And Latin America", True, {"EWC": 0.5, "ILF": 0.5}),
        ("Canada And Mexico", True, {"EWC": 0.5, "EWW": 0.5}),
        ("United States Canada And Mexico", False, HOME),
        # What follows "except" is not in the place.
        ("Americas Excluding United States", False, {"EWC": 0.5, "ILF": 0.5}),
        ("Americas Other Than US", False, {"EWC": 0.5, "ILF": 0.5}),
        ("North Americaexcluding USA", False, {"EWC": 1.0}),
        ("Europe Excluding United Kingdom", True, {"VGK": 1.0}),
        ("Asia Ex Japan", True, {"AAXJ": 1.0}),
        ("All Regions Of The World Except North America And Europe", False, ABROAD),
        ("All Countries Except The United States Of America", False, ABROAD),
        ("Other Than North America", False, ABROAD),
        ("Non North America", False, ABROAD),
        ("Non Domestic", False, ABROAD),
        ("Nonus", False, ABROAD),
        ("Outsideof United States", True, ABROAD),
        ("Others Excluding Europe", True, ABROAD),
        ("Others Excluding Europe", False, UNKNOWN),
        ("Rest Of World", False, ABROAD),
        ("Restof World", False, ABROAD),
        ("Other International", False, ABROAD),
        ("Other Countries", True, ABROAD),
        ("All Other Geographic Areas", True, ABROAD),
        ("Others", True, ABROAD),
        # Without a row for the US, "other" may hold the US.
        ("Other Countries", False, UNKNOWN),
        ("United States And Canada", False, HOME),
        ("Domestic Country", False, HOME),
        ("Segment Geographical Groups Of Countries Group One", True, UNKNOWN),
        ("Other Credit Derivatives", True, UNKNOWN),
        ("Northeast", True, UNKNOWN),
        ("nan", True, UNKNOWN),
    ],
)
def test_a_region_is_placed_by_its_name(words, beside_home, where):
    assert foreign.place(words, beside_home) == where
    assert sum(where.values()) == 1
    assert where.keys() <= foreign.FUNDS | {"home", "unknown"}


def test_the_places_in_the_plan_are_the_ones_in_the_code():
    root = cli.Path(foreign.__file__).parents[3]
    plan = (root / "docs/studies/foreign-sales.md").read_text(encoding="utf8")
    section = plan.split("### Places")[1].split("## What each")[0]
    named = {word for word in section.split("`")[1::2]}
    assert named == foreign.FUNDS
    assert set(foreign.LARGEST) <= foreign.FUNDS and len(set(foreign.LARGEST)) == 10
    assert foreign.FINGERPRINT[:8] in plan and foreign.TABLE.split("/")[5][:7] in plan


def test_shares_add_up_and_nothing_counts_twice():
    rows = read(
        [
            row("a", "domestic", 50, iso3="USA"),
            row("a", "country", 20, iso3="MEX", words="Mexico"),
            row("a", "country", 6, iso3="RUS", words="Russia"),
            row("a", "region", 10, words="Europe"),
            # A subtotal, a correction between segments and a negative number.
            row("a", "region", 36, words="Foreign", nested="subtotal"),
            row("a", "region", 3, words="Intersegment Elimination"),
            row("a", "region", -4, words="Europe"),
            # Puerto Rico and a state of the US are home.
            row("a", "country", 1, iso3="PRI"),
            row("a", "state", 2, words="Texas"),
            # Without a total, and with one that is smaller than the rows.
            row("b", "domestic", 30, iso3="USA", total=""),
            row("b", "foreign_total", 10, words="Non Us", total=""),
            row("c", "domestic", 52.4, iso3="USA", total=100, cik=7),
            row("c", "region", 52.4, words="Americas", total=100, cik=7),
            # Rows that add up to over 105% of the sales count something twice.
            row("d", "domestic", 52.6, iso3="USA"),
            row("d", "region", 52.6, words="Americas"),
            # The row for the US was set aside, and nothing else is at home.
            row("e", "domestic", 40, iso3="USA", nested="subtotal"),
            row("e", "foreign_total", 60, words="Non Us"),
            row("e", "country", 40, iso3="CAN"),
            # Here it was set aside, because a larger row at home holds it.
            row("f", "domestic", 40, iso3="USA", nested="part_of_listed_parent"),
            row("f", "region", 50, words="North America"),
            row("f", "region", 50, words="Europe"),
        ]
    )
    found = foreign.shares(rows)
    assert found["a"]["home"] == pytest.approx(0.53)
    assert found["a"]["places"] == pytest.approx({"EWW": 0.20, "VGK": 0.10})
    # Russia has no fund, and 11 of the 100 are in no row.
    assert found["a"]["unknown"] == pytest.approx(0.06 + 0.11)
    assert found["b"]["places"] == pytest.approx({"VEU": 0.25})
    assert found["c"] == {
        "cik": 7,
        "home": 0.5,
        "unknown": 0.0,
        "places": {"EWC": 0.25, "ILF": 0.25},
    }
    for lost in ("d", "e"):
        assert found[lost] == {"cik": 1, "home": 0.0, "unknown": 1.0, "places": {}}
    assert (found["f"]["home"], found["f"]["places"]) == (0.5, {"VGK": 0.5})


def test_a_new_kind_of_row_stops_the_study():
    with pytest.raises(ValueError, match="Unknown kind"):
        foreign.shares(read([row("a", "moon", 5)]))


# Collecting.


class Sec:
    """The SEC's list and its company pages, with older filings in a second list."""

    def __init__(self, companies, reports=None):
        self.companies, self.of = companies, reports or {}
        self.older_lists = 0

    def listings(self):
        return self.companies

    def about(self, cik):
        return {"sic": "3571", "cik": cik}

    def reports(self, cik, forms, page):
        assert forms == foreign.FORMS and page["cik"] == cik
        for number, (accession, accepted) in enumerate(self.of[cik]):
            self.older_lists += number >= 2
            yield {"accession": accession, "form": "10-K", "accepted": accepted}


def company(cik, ticker, exchange="NYSE"):
    return {
        "cik": cik,
        "ticker": ticker,
        "name": f"{ticker} Corp",
        "exchange": exchange,
    }


@pytest.fixture
def small(monkeypatch):
    content = table(
        [
            row("a", "domestic", 50, iso3="USA"),
            row("b", "domestic", 50, iso3="USA", cik=2),
            row("c", "domestic", 50, iso3="USA", cik=3),
            row("d", "domestic", 50, iso3="USA", cik=5),
        ]
    )
    print_ = hashlib.sha256(content).hexdigest()
    monkeypatch.setattr(foreign, "FINGERPRINT", print_)
    monkeypatch.setattr(foreign, "FEWEST_COMPANIES", 2)
    return content


def test_collect_keeps_the_listed_companies_of_the_table(tmp_path, small):
    listed = [
        company(1, "ONE"),
        company(2, "TWO", "OTC"),
        company(3, "THREE", "Nasdaq"),
        company(4, "FOUR"),
        # A second company under a ticker that is taken.
        company(5, "ONE"),
    ]
    report = foreign.collect(Sec(listed), tmp_path, fetch=lambda: small)
    assert report == {"in_the_table": 4, "companies": 2, "only": None}
    rows = (tmp_path / "companies.jsonl").read_text().splitlines()
    assert [json.loads(x)["ticker"] for x in rows] == ["ONE", "THREE"]
    assert json.loads(rows[0])["cik"] == 1
    assert gzip.decompress((tmp_path / "sales.csv.gz").read_bytes()) == small
    # A second call changes nothing and downloads nothing.
    assert foreign.collect(None, tmp_path, fetch=None) == report
    with pytest.raises(ValueError, match="other limits"):
        foreign.collect(None, tmp_path, only=["ONE"], fetch=None)


def test_another_table_is_refused_and_not_saved(tmp_path, small):
    with pytest.raises(ValueError, match="not the registered one"):
        foreign.collect(Sec([]), tmp_path, fetch=lambda: small + b"\n")
    assert not list(tmp_path.iterdir())


def test_too_few_listed_companies_save_no_list(tmp_path, small):
    with pytest.raises(ValueError, match="Only 1 companies"):
        foreign.collect(Sec([company(1, "ONE")]), tmp_path, fetch=lambda: small)
    assert not (tmp_path / "coverage.json").exists()


def test_a_short_check_names_what_it_cannot_find(tmp_path, small):
    sec = Sec([company(1, "ONE"), company(4, "FOUR")])
    with pytest.raises(ValueError, match="FOUR"):
        foreign.collect(sec, tmp_path, only=["ONE", "FOUR"], fetch=lambda: small)
    found = foreign.collect(sec, tmp_path, only=["ONE"], fetch=lambda: small)
    assert found["companies"] == 1


def test_a_fund_is_kept_however_little_it_trades(tmp_path, small, monkeypatch):
    foreign.collect(
        Sec([company(1, "ONE"), company(3, "THREE")]), tmp_path, fetch=lambda: small
    )
    traded = {"SPY": LARGE, "ONE": LARGE, "THREE": 1e5, "EWW": 1e5}

    def feed(tickers, sessions):
        assert sessions[0] == foreign.PRICES_FROM
        return {t: prices(3, traded[t], days=sessions) for t in tickers if t in traded}

    monkeypatch.setattr(earnings, "download", feed)
    report = foreign.save_prices(tmp_path, clock=CLOCK)
    assert {p.stem for p in (tmp_path / "prices").glob("*.csv")} == {
        "SPY",
        "ONE",
        "EWW",
    }
    assert (report["missing"], report["left"]) == ([], 0)
    assert report["funds_missing"] == sorted(foreign.FUNDS - {"EWW"})
    assert [c["ticker"] for c in fair.priced_companies(tmp_path)] == ["ONE"]


def test_the_minute_of_each_report_comes_from_the_sec(tmp_path, small, monkeypatch):
    rows = [
        row("a1", "domestic", 50, iso3="USA"),
        row("a2", "domestic", 50, iso3="USA"),
        row("b1", "domestic", 50, iso3="USA", cik=2),
    ]
    (tmp_path / "sales.csv.gz").write_bytes(gzip.compress(table(rows)))
    names = [{"cik": 1, "ticker": "ONE", "name": "One"}]
    names.append({"cik": 2, "ticker": "TWO", "name": "Two"})
    text = "".join(json.dumps(x) + "\n" for x in names)
    (tmp_path / "companies.jsonl").write_text(text)
    monkeypatch.setattr(fair, "priced_companies", lambda root: names)
    monkeypatch.setattr(fair, "MOST_UNUSABLE", 1.0)
    late, early = "2016-02-20T21:00:00.000Z", "2015-02-20T21:00:00.000Z"
    sec = Sec(
        [], {1: [("a2", late), ("a1", early), ("x", early)], 2: [("y", late)] * 3}
    )
    assert foreign.describe(sec, tmp_path)["left"] == 0
    # The first company's third filing was not needed, the second one's was.
    assert sec.older_lists == 1
    lines = (tmp_path / "industries.jsonl").read_text().splitlines()
    first, second = map(json.loads, lines)
    assert first["accepted"] == {"a2": late, "a1": early}
    assert (first["sic"], first["fund"], first["note"]) == ("3571", False, None)
    assert second["accepted"] == {}
    reports = foreign.shares(foreign._sales(tmp_path))
    assert foreign._undated(reports, [first, second]) == 1
    assert foreign._undated(reports, [first]) == 0


# The signal.


def flat():
    return prices(1, spread=0.0, days=DAYS)


def jumping(at, size):
    """A price that moves once, at the close of session `at`."""
    frame = flat()
    after = np.arange(len(DAYS)) >= at
    for name in ("Open", "High", "Low", "Close", "Adj Close"):
        frame[name] = frame[name].where(~after, frame[name] * (1 + size))
    frame["Low"] = frame[["Open", "Low", "Close"]].min(axis=1)
    frame["High"] = frame[["Open", "High", "Close"]].max(axis=1)
    return frame


def end_of(year, month):
    ends = foreign.month_ends(INDEX)
    return next(a for a in ends if (DAYS[a].year, DAYS[a].month) == (year, month))


def report(places, unknown=0.0, home=None, cik=1):
    home = 1 - unknown - sum(places.values()) if home is None else home
    return {"cik": cik, "home": home, "unknown": unknown, "places": places}


def filer(**accepted):
    return {"ticker": "ONE", "cik": 1, "accepted": accepted}


def world(**frames):
    calm = {"SPY": flat(), "EWW": flat(), "EWJ": flat(), "VGK": flat()}
    return calm | frames


def test_month_ends_are_the_last_sessions_of_finished_months():
    ends = foreign.month_ends(INDEX)
    assert DAYS[ends[0]] == date(2011, 1, 31)
    # The prices end in the middle of July 2018.
    assert DAYS[ends[-1]] == date(2018, 6, 29)
    assert len(ends) == 90
    # A month whose last session is the last price cannot be told from an open one.
    assert DAYS[foreign.month_ends(INDEX[: ends[-1] + 1])[-1]] == date(2018, 5, 31)


def test_the_signal_is_the_sum_of_shares_times_moves():
    at = end_of(2016, 5)
    frames = world(
        EWW=jumping(at - 5, 0.10), EWJ=jumping(at, -0.20), SPY=jumping(at - 20, 0.01)
    )
    reports = {"a": report({"EWW": 0.3, "EWJ": 0.1, "VGK": 0.1})}
    found = foreign.signals(
        reports, [filer(a="2016-02-20T21:00:00.000Z")], frames, INDEX
    )
    one = found.set_index("at").loc[at]
    expected = 0.3 * 0.09 + 0.1 * -0.21 + 0.1 * -0.01
    assert one["score"] == pytest.approx(expected)
    assert one["by_foreign_sales"] == pytest.approx(expected / 0.5)
    assert one["abroad"] == pytest.approx(0.5)
    # All three moves are more than 21 sessions old at the next month's end but one.
    assert found.set_index("at").loc[end_of(2016, 7), "score"] == pytest.approx(0)


def test_a_move_reaches_back_21_sessions_and_not_one_more():
    at = end_of(2016, 5)
    reports, who = {"a": report({"EWW": 0.5})}, [filer(a="2016-02-20T21:00:00.000Z")]
    for back, seen in ((20, 0.05), (21, 0.0), (-1, 0.0)):
        frames = world(EWW=jumping(at - back, 0.10))
        found = foreign.signals(reports, who, frames, INDEX).set_index("at")
        assert found.loc[at, "score"] == pytest.approx(seen), back


def test_a_report_counts_from_its_minute_until_it_is_too_old():
    at = end_of(2016, 5)
    close = market_hours(DAYS[at])[1]
    frames = world(EWW=jumping(at - 1, 0.10), EWJ=jumping(at - 1, -0.10))
    reports = {"old": report({"EWW": 0.5}), "new": report({"EWJ": 0.5})}

    def score(**accepted):
        found = foreign.signals(reports, [filer(**accepted)], frames, INDEX)
        found = found.set_index("at")["score"]
        return found.get(at)

    def stamp(moment):
        return moment.isoformat().replace("+00:00", "Z")

    old = stamp(close - timedelta(days=300))
    assert score(old=old, new=stamp(close)) == pytest.approx(-0.05)
    assert score(old=old, new=stamp(close + timedelta(seconds=1))) == pytest.approx(
        0.05
    )
    assert score(old=stamp(close - foreign.OLDEST)) == pytest.approx(0.05)
    assert score(old=stamp(close - foreign.OLDEST - timedelta(seconds=1))) is None
    # A report that nobody can date is never used.
    assert score() is None
    assert available(old) < close


def test_who_sells_too_little_abroad_or_hides_too_much_has_no_signal():
    who, frames = [filer(a="2016-02-20T21:00:00.000Z")], world()
    at = end_of(2016, 5)

    def has(places, unknown=0.0):
        found = foreign.signals({"a": report(places, unknown)}, who, frames, INDEX)
        return at in set(found["at"])

    assert has({"EWW": 0.10}) and not has({"EWW": 0.099})
    assert has({"EWW": 0.5}, 0.10) and not has({"EWW": 0.5}, 0.101)
    # A place without a price is unknown, and does not count as abroad.
    assert has({"EWW": 0.5, "THD": 0.10}) and not has({"EWW": 0.5, "THD": 0.11})
    assert not has({"EWW": 0.09, "THD": 0.05})


def test_a_fund_that_starts_later_is_unknown_before():
    at = end_of(2016, 5)
    young = flat()
    young.iloc[: at - 21] = np.nan
    moved, _ = foreign.moves(world(EWW=young), INDEX)
    assert np.isnan(moved["EWW"].iloc[at - 1]) and moved["EWW"].iloc[at] == 0


def test_a_broken_price_makes_the_move_unknown(monkeypatch):
    at = end_of(2016, 5)
    bad = np.zeros(len(DAYS), dtype=bool)
    bad[at - 10] = True
    monkeypatch.setattr(
        foreign, "broken", lambda frame: bad if frame is odd else np.zeros_like(bad)
    )
    odd = flat()
    monkeypatch.setattr(odd, "reindex", lambda index: odd, raising=False)
    moved, _ = foreign.moves(world(EWW=odd), INDEX)
    assert moved["EWW"].iloc[at - 10 : at + 12].isna().all()
    assert moved["EWW"].iloc[[at - 11, at + 12]].notna().all()


def test_a_big_move_is_big_for_that_place_and_matters_to_the_company():
    at = end_of(2016, 5)
    rng = np.random.default_rng(4)
    noisy = flat()
    noisy[["Open", "High", "Low", "Close", "Adj Close"]] *= np.exp(
        rng.normal(0, 0.004, len(DAYS)).cumsum()
    )[:, None]
    moved, _ = foreign.moves(world(EWW=noisy), INDEX)
    usual = moved["EWW"].iloc[at - 21 - 251 : at - 20].std()
    who = [filer(a="2016-02-20T21:00:00.000Z")]
    for times, share, big in (
        (2.1, 0.05, True),
        (1.9, 0.05, False),
        (2.1, 0.04, False),
    ):
        frame = noisy.copy()
        # It moves in the first of the 21 sessions, so that many values already hold the
        # move at the month's end. They must not count for what is usual.
        size = (1 + times * usual) / (1 + moved["EWW"].iloc[at]) - 1
        later = np.arange(len(DAYS)) >= at - 20
        frame.loc[later, ["Open", "High", "Low", "Close", "Adj Close"]] *= 1 + size
        frame["Low"] = frame[["Open", "Low", "Close"]].min(axis=1)
        frame["High"] = frame[["Open", "High", "Close"]].max(axis=1)
        reports = {"a": report({"EWW": share, "VGK": 0.3})}
        found = foreign.signals(reports, who, world(EWW=frame), INDEX).set_index("at")
        assert bool(found.loc[at, "big"]) is big, (times, share)


def test_nothing_after_the_month_end_changes_a_signal():
    at = end_of(2016, 5)
    rng = np.random.default_rng(8)
    names = ["SPY", "EWW", "EWJ", "VGK"]
    frames = {n: prices(20 + i, days=DAYS) for i, n in enumerate(names)}
    reports = {
        "a": report({"EWW": 0.4, "EWJ": 0.2}),
        "b": report({"VGK": 0.4}),
    }
    who = [filer(a="2016-02-20T21:00:00.000Z", b="2016-06-20T21:00:00.000Z")]
    before = foreign.signals(reports, who, frames, INDEX)
    changed = {}
    for name, frame in frames.items():
        frame = frame.copy()
        factor = np.exp(rng.normal(0, 0.05, len(DAYS) - at - 1).cumsum())
        columns = ["Open", "High", "Low", "Close", "Adj Close"]
        frame.iloc[at + 1 :, [frame.columns.get_loc(c) for c in columns]] *= factor[
            :, None
        ]
        changed[name] = frame
    after = foreign.signals(reports, who, changed, INDEX)
    past = before["at"] <= at
    pd.testing.assert_frame_equal(before[past], after[after["at"] <= at])
    assert past.sum() == 4 and not before[~past].equals(after[after["at"] > at])


# Judging.


def judged(verdict="pass", main_bp=50.0):
    return {"verdict": verdict, "main_bp": main_bp}


@pytest.mark.parametrize(
    ("knows", "pays", "before", "since", "said"),
    [
        ("pass", "pass", 5.0, 5.0, "pass"),
        ("pass", "pass", -5.0, 5.0, "inconclusive"),
        ("pass", "pass", 5.0, None, "inconclusive"),
        ("pass", "inconclusive", 5.0, 5.0, "inconclusive"),
        ("inconclusive", "pass", 5.0, 5.0, "inconclusive"),
        ("inconclusive", "inconclusive", 5.0, 5.0, "inconclusive"),
        ("fail", "pass", 5.0, 5.0, "fail"),
        ("fail", "fail", -5.0, -5.0, "fail"),
        ("too few events", "pass", 5.0, 5.0, "inconclusive"),
    ],
)
def test_the_rule_of_the_plan(knows, pays, before, since, said):
    halves = judged(main_bp=before), judged(main_bp=since)
    assert foreign.verdict(judged(knows), judged(pays), *halves) == said


NAMES = [f"N{i:03d}" for i in range(90)]
PLACES = sorted(foreign.LARGEST)
REGIONS = {"VGK": "Europe", "ILF": "Latin America", "VEU": "Rest Of World"}


def moved(steps):
    """Prices with these daily moves. A stock opens where it closed, so nobody can buy
    a move that is over."""
    frame, factor = flat(), np.exp(steps.cumsum())
    for column in ("Close", "Adj Close"):
        frame[column] *= factor
    frame["Open"] *= np.concatenate([[1.0], factor[:-1]])
    ends = frame[["Open", "Close"]]
    frame["High"], frame["Low"] = ends.max(axis=1), ends.min(axis=1)
    frame["Volume"] = LARGE / frame["Close"]
    return frame


def invent(slow):
    """Places and stocks that sell there. A move of a place reaches a stock by its
    share: a fifth of it at once, and `slow` of it over the next 21 sessions."""
    rng = np.random.default_rng(5)
    funds = rng.normal(0, 0.012, (len(DAYS), len(PLACES)))
    share = rng.dirichlet(np.full(len(PLACES), 0.3), len(NAMES))
    share *= rng.uniform(0.2, 0.9, len(NAMES))[:, None]
    # The table says "Asia Pacific", which is half of each.
    both = [PLACES.index("VPL"), PLACES.index("AAXJ")]
    share[:, both] = share[:, both].mean(axis=1, keepdims=True)
    late = np.zeros_like(funds)
    for back in range(1, 22):
        late[back:] += funds[:-back] / 21
    stocks = rng.normal(0, 0.008, (len(DAYS), len(NAMES)))
    stocks += (0.2 * funds + slow * late) @ share.T
    frames = {"SPY": flat()}
    frames |= {name: moved(funds[:, i]) for i, name in enumerate(PLACES)}
    frames |= {name: moved(stocks[:, i]) for i, name in enumerate(NAMES)}
    return frames, share


def sold(name, cik, share):
    """The rows of one report, in percent of sales."""
    country = {fund: iso3 for iso3, fund in foreign.COUNTRIES.items()}
    rows = [row(name, "domestic", 100 * (1 - share.sum()), iso3="USA", cik=cik)]
    for fund, part in zip(PLACES, 100 * share, strict=True):
        if fund == "VPL":
            rows.append(row(name, "region", 2 * part, words="Asia Pacific", cik=cik))
        elif fund in REGIONS:
            rows.append(row(name, "region", part, words=REGIONS[fund], cik=cik))
        elif fund != "AAXJ":
            rows.append(row(name, "country", part, iso3=country[fund], cik=cik))
    return rows


def save(root, frames, share):
    """What the first three commands leave behind."""
    (root / "prices").mkdir(parents=True)
    for name, frame in frames.items():
        frame.to_csv(root / "prices" / f"{name}.csv")
    rows, companies, about = [], [], []
    for cik, name in enumerate(NAMES):
        accepted = {
            f"{name}-{year}": f"{year}-02-{1 + cik % 27:02d}T21:00:00.000Z"
            for year in range(2012, 2019)
        }
        for accession in accepted:
            rows += sold(accession, cik, share[cik])
        companies.append({"cik": cik, "ticker": name, "name": f"{name} Corp"})
        about.append(
            {"cik": cik, "ticker": name, "sic": "3571", "fund": False, "note": None}
            | {"accepted": accepted}
        )
    for file, lines in (("companies", companies), ("industries", about)):
        text = "".join(json.dumps(line) + "\n" for line in lines)
        (root / f"{file}.jsonl").write_text(text)
    (root / "sales.csv.gz").write_bytes(gzip.compress(table(rows)))
    (root / "through.txt").write_text(str(DAYS[-1]))
    (root / "coverage.json").write_text('{"only": null}')
    (root / "priced.json").write_text('{"missing": []}')
    return root


@pytest.fixture(autouse=True)
def cheap(monkeypatch):
    monkeypatch.setattr(foreign, "DRAWS", 300)
    monkeypatch.setattr(foreign, "FEWEST_MONTHS", 30)
    monkeypatch.setattr(foreign, "FEWEST_A_MONTH", 50)
    # The invented world has prices for the ten large places only.
    monkeypatch.setattr(foreign, "MOST_PLACES_LOST", len(foreign.FUNDS) - 10)
    monkeypatch.setattr(bench, "STOCKS_LEAST", 40)
    monkeypatch.setattr(bench, "PER_NUMBER", 5)


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """One world where stocks follow slowly, and one where they follow at once."""
    return {
        name: save(tmp_path_factory.mktemp(name) / "study", *invent(slow))
        for name, slow in (("slow", 0.35), ("quick", 0.0))
    }


def test_a_world_where_stocks_follow_slowly_is_told_from_one_where_they_do_not(worlds):
    slow, quick = (foreign.measure(worlds[name]) for name in ("slow", "quick"))
    assert slow["knows_something"] and slow["knows"]["verdict"] == "pass"
    assert slow["knows"]["main_bp"] > 100 > abs(quick["knows"]["main_bp"])
    assert not quick["knows_something"] and quick["verdict"] != "pass"
    # April 2015 to March 2018, whose 63 sessions are over by July 13.
    assert (slow["first_month"], slow["last_month"]) == ("2015-04-30", "2018-03-29")
    assert slow["months"] == 36 and slow["companies"] == len(NAMES)
    assert slow["knows"]["events"] == slow["pays"]["events"] == 36 * len(NAMES)
    assert slow["undated_reports"] == slow["without_prices"] == 0
    assert slow["places_without_prices"] == sorted(foreign.FUNDS - set(PLACES))
    assert slow["tries"] == bench.ATTEMPTS
    # Large stocks cost 0.10% a side, and only the second question pays them.
    free, paid = (
        slow["secondary"][f"{x}_sessions"] for x in ("knows_in_63", "pays_in_21")
    )
    assert free["main_bp"] - slow["pays"]["main_bp"] == pytest.approx(20, abs=0.11)
    assert slow["knows"]["main_bp"] - paid["main_bp"] == pytest.approx(20, abs=0.11)
    # Nothing is judged twice, and nothing changes afterwards.
    again = foreign.measure(worlds["slow"])
    assert again == slow


def test_a_second_calculation_agrees(worlds):
    report = foreign.measure(worlds["slow"])
    rows = pd.read_csv(worlds["slow"] / "signals.csv.gz", parse_dates=["month_end"])
    rows = rows[rows["month_end"] >= "2015-04-01"]
    assert set(rows["group"]) == {0}
    gaps = []
    for horizon in (21, 63):
        best, worst = [], []
        for _, month in rows.groupby("month_end"):
            # Against the average of the other stocks of the month.
            values = month[f"return_{horizon}"]
            others = (values.sum() - values) / (len(values) - 1)
            order = month["score"].argsort().to_numpy()
            fifth = len(month) // 5
            beyond = (values - others).to_numpy()
            best.append(beyond[order[-fifth:]].mean())
            worst.append(beyond[order[:fifth]].mean())
        gaps.append(1e4 * (np.mean(best) - np.mean(worst)))
    assert report["knows"]["main_bp"] == pytest.approx(gaps[0], abs=0.3)
    assert report["pays"]["main_bp"] == pytest.approx(gaps[1] - 20, abs=0.3)


def test_every_question_is_asked_as_registered(worlds, tmp_path, monkeypatch):
    asked = []

    def judge(signals, data, index, plan, *, draws):
        asked.append((plan, signals, data, index))
        return judged("pass", 5.0) | {"events": len(signals)}

    monkeypatch.setattr(bench, "judge", judge)
    monkeypatch.setattr(foreign, "judge", None, raising=False)
    root = copied(worlds["slow"], tmp_path)
    report = foreign.measure(root)
    plan = bench.Plan
    assert [a[0] for a in asked] == [
        plan("ranking", horizon=21, cell="M", charged=False),
        plan("ranking", horizon=63, cell="M"),
        plan("ranking", horizon=63, cell="M"),
        plan("ranking", horizon=63, cell="M"),
        plan("ranking", horizon=5, cell="M", charged=False),
        plan("ranking", horizon=63, cell="M", charged=False),
        plan("ranking", horizon=21, cell="M"),
        plan("ranking", horizon=21, cell="M", charged=False),
        plan("ranking", horizon=63, cell="M"),
        plan("ranking", horizon=21, cell="M", charged=False),
        plan("ranking", horizon=21, cell="M", charged=False),
        plan("ranking", horizon=21, cell="M", charged=False),
    ]
    assert plan("ranking").part == 0.2 and plan("ranking").charged
    months = [
        sorted({f"{day:%Y-%m}" for day in index[signals["at"].to_numpy()]})
        for _, signals, _, index in asked
    ]
    whole = ("2015-04", "2018-03")
    assert [(m[0], m[-1]) for m in months[:3]] == [whole] * 3
    # These prices end before 2021, so the later half is empty here.
    assert months[3] == []
    assert (months[9][0], months[9][-1]) == ("2012-02", "2015-03")
    assert report["verdict"] == "pass"
    # Only the two plain questions leave out the comparison with similar stocks.
    similar = asked[0][2]["return_21"]
    same = [a[2]["return_21"] is similar for a in asked]
    assert same == [True] * 7 + [False, False] + [True] * 3
    # The weights by foreign sales alone are other scores for the same stocks.
    main, other = asked[0][1], asked[10][1]
    assert main["ticker"].equals(other["ticker"])
    ratio = (main["score"] / other["score"]).round(4)
    assert ratio.between(0.2, 0.9).all() and ratio.nunique() > 80
    big = asked[11][1]
    assert 0 < len(big) < len(main) / 2


def copied(root, target):
    """The same inputs without a result."""
    shutil.copytree(
        root, target / "study", ignore=shutil.ignore_patterns("result.json")
    )
    return target / "study"


def test_places_are_neither_bought_nor_compared_with(worlds, tmp_path, monkeypatch):
    seen = {}

    def compared(frames, index, funds, sectors):
        seen.update(names=set(frames), funds=funds, sectors=sectors)
        raise RuntimeError("Seen enough.")

    monkeypatch.setattr(fair, "compared", compared)
    root = copied(worlds["slow"], tmp_path)
    path = root / "industries.jsonl"
    path.write_text(path.read_text().replace('"fund": false', '"fund": true', 1))
    with pytest.raises(RuntimeError, match="Seen enough"):
        foreign.measure(root)
    assert seen["names"] == {"SPY", *NAMES}
    assert seen["funds"] == {"N000"} and set(seen["sectors"]) == set(NAMES[1:])


def test_gaps_in_the_data_stop_the_study(worlds, tmp_path, monkeypatch):
    root = copied(worlds["slow"], tmp_path)

    def refused(match):
        with pytest.raises(ValueError, match=match):
            foreign.measure(root)
        assert not (root / "result.json").exists()

    missing = [f"X{i}" for i in range(14)]
    (root / "priced.json").write_text(json.dumps({"missing": missing}))
    refused("14 of 90 companies have no prices")
    (root / "priced.json").write_text(json.dumps({"missing": missing[:13]}))
    with monkeypatch.context() as patch:
        patch.setattr(foreign, "FEWEST_MONTHS", 37)
        refused("in 36 months")
    with monkeypatch.context() as patch:
        patch.setattr(foreign, "FEWEST_A_MONTH", 91)
        refused("in 36 months")
    (root / "prices/EWJ.csv").rename(root / "EWJ.csv")
    refused("No prices for the places .*'EWJ'")
    path = root / "industries.jsonl"
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[1:]))
    refused("foreign-companies to its end")
    damaged = [x.replace('"note": null', '"note": "not found"') for x in lines[:2]]
    path.write_text("".join(damaged + lines[2:]))
    refused("2 of 90 companies have no usable page")


def test_a_few_small_places_can_be_missing_but_no_large_one(monkeypatch):
    monkeypatch.undo()
    small = sorted(foreign.FUNDS - set(foreign.LARGEST))
    assert foreign.refuse_lost_places(foreign.FUNDS) == []
    assert foreign.refuse_lost_places(foreign.FUNDS - set(small[:5])) == small[:5]
    with pytest.raises(ValueError, match="No prices for the places"):
        foreign.refuse_lost_places(foreign.FUNDS - set(small[:6]))
    for name in foreign.LARGEST:
        with pytest.raises(ValueError, match=name):
            foreign.refuse_lost_places(foreign.FUNDS - {name})


def test_the_halves_meet_at_the_registered_day(worlds, tmp_path, monkeypatch):
    seen = []

    def judge(signals, data, index, plan, *, draws):
        seen.append(index[signals["at"].to_numpy()])
        return judged("pass", 5.0)

    monkeypatch.setattr(bench, "judge", judge)
    monkeypatch.setattr(earnings, "SPLIT", date(2017, 1, 1))
    foreign.measure(copied(worlds["slow"], tmp_path))
    _, _, before, since, *_ = seen
    assert (str(before.min().date()), str(before.max().date())) == (
        "2015-04-30",
        "2016-12-30",
    )
    assert (str(since.min().date()), str(since.max().date())) == (
        "2017-01-31",
        "2018-03-29",
    )


def test_a_stock_that_trades_too_little_is_left_out(worlds, tmp_path, monkeypatch):
    monkeypatch.setattr(foreign, "DRAWS", 50)
    root = copied(worlds["quick"], tmp_path)
    path = root / "prices/N007.csv"
    frame = pd.read_csv(path, index_col=0)
    frame["Volume"] /= 100
    frame.to_csv(path)
    report = foreign.measure(root)
    rows = pd.read_csv(root / "signals.csv.gz")
    assert "N007" not in set(rows["ticker"]) and rows["ticker"].nunique() == 89
    assert report["companies"] == 89


def test_a_result_belongs_to_its_inputs(worlds, tmp_path):
    foreign.measure(worlds["slow"])
    root = tmp_path / "study"
    shutil.copytree(worlds["slow"], root)
    path = root / "industries.jsonl"
    before = path.read_text()
    path.write_text(before.replace("T21:00", "T22:00", 1))
    with pytest.raises(ValueError, match="inputs changed"):
        foreign.measure(root)
    path.write_text(before)
    foreign.measure(root)
    (root / "through.txt").write_text(str(DAYS[-2]))
    with pytest.raises(ValueError, match="inputs changed"):
        foreign.measure(root)


def test_the_registered_sizes(monkeypatch):
    monkeypatch.undo()
    assert (foreign.FEWEST_MONTHS, foreign.FEWEST_A_MONTH) == (100, 300)
    assert (foreign.HOLD, foreign.LONGER, foreign.OLDEST.days) == (21, 63, 460)
    assert (foreign.LEAST_ABROAD, foreign.MOST_UNKNOWN) == (0.10, 0.10)
    assert (foreign.BIG, foreign.NOTABLE, foreign.DRAWS) == (2.0, 0.05, 5000)
    assert (foreign.UNSEEN_FROM, foreign.PRICES_FROM) == (
        date(2015, 4, 1),
        date(2011, 1, 3),
    )
    assert (foreign.MOST_WITHOUT_PRICES, foreign.MOST_PLACES_LOST) == (0.15, 5)
    assert (foreign.MOST_COUNTED, earnings.SPLIT) == (1.05, date(2021, 1, 1))


def test_the_commands_lead_to_the_functions(tmp_path, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(cli, "Edgar", lambda: "sec")
    for name in ("collect", "save_prices", "describe", "measure"):
        monkeypatch.setattr(
            foreign, name, lambda *a, name=name, **k: called.append((name, a, k)) or {}
        )
    for command in ("collect --only KO MMM", "prices", "companies", "measure"):
        words = f"foreign-{command}".split()
        monkeypatch.setattr(sys, "argv", ["archer.events", str(tmp_path), *words])
        cli.main()
        assert json.loads(capsys.readouterr().out) == {}
    assert called == [
        ("collect", ("sec", tmp_path), {"only": ["KO", "MMM"]}),
        ("save_prices", (tmp_path,), {}),
        ("describe", ("sec", tmp_path), {}),
        ("measure", (tmp_path,), {}),
    ]
