"""The company table, from invented reports and prices."""

import csv
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
import requests
from hypothesis import given
from hypothesis import strategies as st
from test_crowd import DAYS, INDEX, PRICES, close, prices

from archer.companies import table
from archer.companies.facts import figures, known, load, past_year, shares, trim
from archer.events.edgar import Edgar

SINCE = date(2015, 1, 1)
AS_OF = DAYS[860]


def line(end, value, filed, start=None, form="10-Q"):
    row = {"end": end, "val": value, "filed": filed, "form": form}
    return row | ({"start": start} if start else {})


def page(**tags):
    """Tags with a dot in the name of the unit, such as shares."""
    found = {}
    for tag, rows in tags.items():
        unit = "shares" if "Shares" in tag else "USD"
        group = "dei" if tag.startswith("Entity") else "us-gaap"
        found.setdefault(group, {})[tag] = {"units": {unit: rows}}
    return {"facts": found}


def read(**tags):
    return load(trim(page(**tags), SINCE))


# Fiscal year 2022 earned 100, its first half 40, and the first half of 2023 earned 55.
INCOME = [
    line("2022-06-30", 40, "2022-08-01", "2022-01-01"),
    line("2022-06-30", 22, "2022-08-01", "2022-04-01"),
    line("2022-12-31", 100, "2023-02-20", "2022-01-01", "10-K"),
    line("2023-06-30", 55, "2023-08-01", "2023-01-01"),
    line("2023-06-30", 30, "2023-08-01", "2023-04-01"),
    line("2022-06-30", 40, "2023-08-01", "2022-01-01"),
]


def test_past_year_joins_the_last_full_year_and_the_newest_months():
    facts = read(NetIncomeLoss=INCOME)
    periods = known(facts, "NetIncomeLoss", date(2023, 8, 2))
    assert past_year(periods, date(2023, 6, 30)) == (115, date(2023, 8, 1))
    assert past_year(periods, date(2022, 12, 31)) == (100, date(2023, 2, 20))
    # Without the full year before, the total is unknown.
    assert past_year(periods, date(2022, 6, 30)) is None


def test_a_report_counts_from_the_day_after_its_filing():
    facts = read(NetIncomeLoss=INCOME, Assets=[line("2022-12-31", 9, "2023-02-20")])
    assert figures(facts, date(2023, 2, 20)) is None
    row = figures(facts, date(2023, 2, 21))
    assert row["net_income"] == 100 and row["filed"] == "2023-02-20"


def test_a_restated_period_changes_only_after_the_restatement():
    rows = [line("2022-12-31", 500, "2023-02-20", form="10-K")]
    rows.append(line("2022-12-31", 450, "2023-05-10", form="10-K/A"))
    facts = read(Assets=rows)
    assert figures(facts, date(2023, 5, 10))["assets"] == 500
    assert figures(facts, date(2023, 5, 11))["assets"] == 450


def test_other_forms_and_currencies_are_ignored():
    found = page(Assets=[line("2022-12-31", 5, "2023-02-20", form="S-1")])
    found["facts"]["us-gaap"]["Assets"]["units"]["CAD"] = [
        line("2022-12-31", 7, "2023-02-20", form="10-K")
    ]
    assert trim(found, SINCE) == {}


def test_all_figures_belong_to_the_newest_period():
    assets = [
        line("2022-06-30", 80, "2022-08-01"),
        line("2022-12-31", 90, "2023-02-20", form="10-K"),
        line("2023-06-30", 99, "2023-08-01"),
    ]
    old = [line("2022-12-31", 60, "2023-02-20", form="10-K")]
    facts = read(NetIncomeLoss=INCOME, Assets=assets, StockholdersEquity=old)
    row = figures(facts, date(2023, 9, 1))
    assert row["period_end"] == "2023-06-30" and row["assets"] == 99
    assert row["assets_before"] == 80 and row["net_income"] == 115
    # The older equity is not mixed with newer figures.
    assert row["equity"] is None
    # After nine months without a report, nothing is known.
    assert figures(facts, date(2023, 6, 30) + timedelta(days=271)) is None


def test_broadest_revenue_wins_and_gross_profit_can_be_derived():
    def year(value):
        return [line("2022-12-31", value, "2023-02-20", "2022-01-01", "10-K")]

    facts = read(
        Assets=[line("2022-12-31", 9, "2023-02-20", form="10-K")],
        RevenueFromContractWithCustomerExcludingAssessedTax=year(70),
        Revenues=year(100),
        CostOfRevenue=year(40),
    )
    row = figures(facts, date(2023, 3, 1))
    assert row["revenue"] == 100 and row["gross_profit"] == 60
    assert "cost_of_revenue" not in row


def test_shares_follow_splits_from_the_right_day():
    cover = [line("2023-02-10", 100, "2023-02-20", form="10-K")]
    average = [line("2022-12-31", 98, "2023-02-20", "2022-01-01", "10-K")]
    facts = read(
        EntityCommonStockSharesOutstanding=cover,
        WeightedAverageNumberOfSharesOutstandingBasic=average,
    )
    day = date(2023, 6, 1)
    assert shares(facts, day, {}) == (100, "")
    assert shares(facts, day, {date(2023, 5, 1): 2.0}) == (200, "")
    # A split before the cover's date is already counted.
    assert shares(facts, day, {date(2023, 2, 9): 2.0}) == (100, "")
    # Reports restate averages for splits until the filing, unlike the cover.
    average_only = read(WeightedAverageNumberOfSharesOutstandingBasic=average)
    assert shares(average_only, day, {date(2023, 2, 15): 2.0}) == (98, "")
    wrong = read(
        EntityCommonStockSharesOutstanding=[line("2023-02-10", 1e5, "2023-02-20")],
        WeightedAverageNumberOfSharesOutstandingBasic=average,
    )
    assert shares(wrong, day, {}) == (None, "share counts disagree")
    assert shares(facts, date(2024, 6, 1), {}) == (None, "no share count")


@given(
    st.lists(
        st.tuples(st.integers(0, 12), st.integers(20, 90), st.integers(1, 999)),
        max_size=30,
    ),
    st.integers(0, 1200),
)
def test_later_reports_never_change_the_past(reports, after):
    as_of = date(2020, 6, 1) + timedelta(days=after)
    rows = []
    for quarter, wait, value in reports:
        end = date(2020, 3, 31) + timedelta(days=91 * quarter)
        rows.append(line(str(end), value, str(end + timedelta(days=wait))))
    before = [r for r in rows if r["filed"] < str(as_of)]
    assert figures(read(Assets=rows), as_of) == figures(read(Assets=before), as_of)


def shown(frame, at=860):
    frame = frame.copy()
    if "Stock Splits" not in frame:
        frame["Stock Splits"] = 0.0
    return table.price_row(frame, INDEX, DAYS[at])


def test_price_row_uses_only_the_past():
    frame = prices(3)
    row = shown(frame)
    level = frame["Adj Close"].to_numpy()
    assert row["year_return"] == pytest.approx(level[839] / level[608] - 1)
    assert row["month_return"] == pytest.approx(level[860] / level[839] - 1)
    assert row["group"] == "large" and 0.009 < row["volatility"] < 0.012
    later = frame.copy()
    later.loc[INDEX[861] :, PRICES] *= 3
    later.loc[INDEX[861] :, "Volume"] *= 9
    assert shown(later) == row


def test_unusable_prices_are_named_or_left_blank():
    frame = prices(3)
    thin = frame.assign(Volume=1000.0)
    assert shown(thin) == {"problem": "trades too little"}
    young = frame.copy()
    young.loc[: INDEX[820], PRICES] = np.nan
    assert shown(young) == {"problem": "prices incomplete"}
    newer = frame.copy()
    newer.loc[: INDEX[700], PRICES] = np.nan
    row = shown(newer)
    assert row["year_return"] is None and row["volatility"] is None
    assert row["month_return"] is not None

    def broken(at):
        other = frame.copy()
        other.loc[INDEX[at] :, PRICES] *= 20
        other.loc[INDEX[at] :, "Volume"] *= 0.5
        return shown(other)

    assert broken(840) == {"problem": "price broken"}
    old = broken(700)
    assert old["year_return"] is None and old["volatility"] is None
    assert broken(500)["year_return"] is not None


END = str(AS_OF - timedelta(days=60))
FILED = str(AS_OF - timedelta(days=20))


def report(shares_out=5e6, equity=2e8):
    start = str(AS_OF - timedelta(days=60 + 364))
    year = [line(END, 5e7, FILED, start, "10-K")]
    return page(
        Assets=[line(END, 5e8, FILED, form="10-K")],
        StockholdersEquity=[line(END, equity, FILED, form="10-K")],
        NetIncomeLoss=year,
        EntityCommonStockSharesOutstanding=[line(END, shares_out, FILED, form="10-K")],
    )


class Sec:
    def __init__(self):
        self.asked, self.stop = [], None
        self.pages = {1: report(), 2: None, 3: report(), 5: report(100, 5e10)}

    def listings(self):
        rows = [(1, "GOOD"), (2, "FUND"), (3, "THIN"), (4, "GONE"), (5, "RARE")]
        found = [
            {"cik": c, "name": t.title(), "ticker": t, "exchange": "NYSE"}
            for c, t in rows
        ]
        return [*found, found[0] | {"cik": 9, "ticker": "OTCX", "exchange": "OTC"}]

    def facts(self, cik):
        if cik == self.stop:
            raise requests.ConnectionError
        self.asked.append(cik)
        return self.pages[cik]

    def about(self, cik):
        return {"sic": "3571", "sicDescription": "Electronic Computers"}


@pytest.fixture
def go(tmp_path, monkeypatch):
    frames = {n: prices(i) for i, n in enumerate(("GOOD", "FUND", "THIN", "RARE"))}
    frames["THIN"]["Volume"] = 1000.0
    asked = []

    def feed(symbols, sessions):
        asked.extend(symbols)
        first, last = str(sessions[0]), str(sessions[-1])
        return {
            n: frames[n].loc[first:last].assign(**{"Stock Splits": 0.0})
            for n in symbols
            if n in frames
        }

    monkeypatch.setattr(table, "download", feed)
    moment = close(861) + timedelta(hours=2)

    def run(sec):
        return table.build(tmp_path, edgar=sec, clock=lambda: moment)

    run.frames, run.asked, run.root = frames, asked, tmp_path
    return run


def test_table_keeps_good_companies_and_counts_the_rest(go):
    sec = Sec()
    result = go(sec)
    rows = list(csv.DictReader((go.root / "table.csv").open()))
    assert [r["ticker"] for r in rows] == ["GOOD", "RARE"]
    good = rows[0]
    assert float(good["market_cap"]) == pytest.approx(5e6 * float(good["close"]), abs=1)
    assert float(good["net_income"]) == 5e7 and good["filed"] == FILED
    assert good["industry"] == "Electronic Computers"
    assert result["as_of"] == str(AS_OF) and result["listed"] == 5
    assert result["companies"] == 2 and result["complete"] == 1
    # A hundred shares cannot carry this trading.
    assert rows[1]["market_cap"] == ""
    assert result["left_out"] == {
        "trades too little": 1,
        "no prices": 1,
        "no current report": 1,
        "kept, share count implausible": 1,
    }
    # One of five companies without prices is too many.
    assert result["problems"] == ["1 companies have no prices"]
    # The SEC is never asked about stocks that trade too little.
    assert sec.asked == [1, 2, 5]


def test_a_stopped_run_continues_without_asking_twice(go):
    sec = Sec()
    sec.stop = 5
    with pytest.raises(requests.ConnectionError):
        go(sec)
    sec.stop = None
    first = go(sec)
    assert sec.asked == [1, 2, 5]
    assert go(sec) == first and sec.asked == [1, 2, 5]
    # Only the failed download is tried again.
    assert go.asked.count("GOOD") == 1 and go.asked.count("GONE") == 3


def test_edgar_pages(monkeypatch):
    rows = [[1, "One", "ONEF", "OTC"], [1, "One", "ONE", "NYSE"], [2, "Two", "T", None]]
    rows += [[1, "One", "ONE-P", "NYSE"]]
    listing = {"fields": ["cik", "name", "ticker", "exchange"], "data": rows}
    missing = requests.HTTPError(response=type("R", (), {"status_code": 404})())

    def get(self, url):
        if "companyfacts/CIK0000000007" in url:
            raise missing
        found = listing if url.endswith("exchange.json") else {"facts": {}}
        return type("R", (), {"json": lambda self: json.loads(json.dumps(found))})()

    monkeypatch.setattr(Edgar, "_get", get)
    sec = Edgar("A b@c.d")
    assert [r["ticker"] for r in sec.listings()] == ["ONE", "T"]
    assert sec.facts(7) is None and sec.facts(8) == {"facts": {}}


def test_index_covers_the_window():
    assert pd.Timestamp(AS_OF) == INDEX[860]
