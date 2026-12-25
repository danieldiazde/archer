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

from archer.companies import check, table
from archer.companies.facts import (
    figures,
    known,
    load,
    others_own_much,
    past_year,
    public_shares,
    shares,
    trim,
)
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


# The Texas Stock Exchange opened in 2026, and a fixed list of names left it out.
EXCHANGE = {"GOOD": "TXSE", "FUND": "NYSE", "THIN": "Nasdaq", "GONE": "CBOE"}
EXCHANGE |= {"RARE": "NYSE"}


class Sec:
    def __init__(self):
        self.asked, self.stop = [], None
        self.pages = {1: report(), 2: None, 3: report(), 5: report(100, 5e10)}

    def listings(self):
        rows = [(1, "GOOD"), (2, "FUND"), (3, "THIN"), (4, "GONE"), (5, "RARE")]
        found = [
            {"cik": c, "name": t.title(), "ticker": t, "exchange": EXCHANGE.get(t)}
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
    run.moment = lambda: moment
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


FLOAT_DAY = date(2022, 6, 30)


def floats(*rows):
    return read(EntityPublicFloat=[line(*row, form="10-K") for row in rows])


def test_public_float_becomes_shares_at_the_price_of_its_day():
    facts = floats(("2022-06-30", 1000, "2023-02-20"))
    day = date(2023, 6, 1)
    closes = {"2022-05-31": 40.0, "2022-06-30": 20.0, "2022-07-29": 10.0}
    assert public_shares(facts, day, closes) == 50
    # The nearest month, at most 20 days away.
    assert public_shares(facts, day, {"2022-06-10": 4.0, "2022-05-31": 8.0}) == 250
    assert public_shares(facts, day, {"2022-07-20": 8.0}) == 125
    assert public_shares(facts, day, {"2022-07-21": 8.0}) is None
    assert public_shares(facts, day, {}) is None
    # Nobody knew it on the day of its filing.
    assert public_shares(facts, date(2023, 2, 20), closes) is None
    assert public_shares(facts, date(2023, 2, 21), closes) == 50


def test_the_newest_positive_float_counts():
    facts = floats(
        ("2022-06-30", 1000, "2023-02-20"),
        # Filed later, but about an older day.
        ("2021-06-30", 7000, "2023-03-01"),
        ("2023-06-30", 0, "2023-08-01"),
        ("2023-09-30", -5, "2023-10-01"),
    )
    closes = {"2021-06-30": 1.0, "2022-06-30": 1.0, "2023-06-30": 1.0}
    assert public_shares(facts, date(2024, 1, 1), closes) == 1000


def counted(cover, diluted=None):
    tags = {
        "EntityCommonStockSharesOutstanding": [line("2023-02-10", cover, "2023-02-20")]
    }
    if diluted:
        tags["WeightedAverageNumberOfDilutedSharesOutstanding"] = [
            line("2022-12-31", diluted, "2023-02-20", "2022-01-01", "10-K")
        ]
    return read(**tags)


@pytest.mark.parametrize(
    "count, fits", [(59, False), (60, True), (1000, True), (1001, False)]
)
def test_a_count_must_fit_the_public_shares(count, fits):
    found = shares(counted(count), date(2023, 6, 1), {}, 100.0)
    problem = "share count does not fit the public float"
    assert found == ((count, "") if fits else (None, problem))


def test_the_first_count_that_fits_is_kept():
    day = date(2023, 6, 1)
    # The cover is a thousand times too large, the diluted average is right.
    wrong = counted(150_000, 150)
    assert shares(wrong, day, {}, 100.0) == (150, "")
    # The first that fits is taken, whether it is the smaller or the larger one.
    assert shares(counted(120, 150), day, {}, 100.0) == (120, "")
    assert shares(counted(150, 120), day, {}, 100.0) == (150, "")
    assert shares(wrong, day, {}) == (None, "share counts disagree")
    # Some report their averages in millions and the cover in single shares.
    millions = counted(705_784_744, 708.3)
    assert shares(millions, day, {}) == (None, "share counts disagree")
    assert shares(millions, day, {}, 714e6) == (705_784_744, "")
    only = read(
        WeightedAverageNumberOfDilutedSharesOutstanding=[
            line("2022-12-31", 150, "2023-02-20", "2022-01-01", "10-K")
        ]
    )
    assert shares(only, day, {}) == (150, "")
    # Public shares are on today's scale, so the count must be too.
    split = {date(2023, 5, 1): 20.0}
    assert shares(counted(10), day, split, 100.0) == (200, "")


def test_month_closes_hold_the_last_close_of_each_month_up_to_the_day():
    frame = prices(3)
    month = INDEX[700].to_period("M")
    month_end = max(d for d in INDEX if d.to_period("M") == month)
    at = 860
    frame.loc[month_end, PRICES] = np.nan
    closes = shown(frame, at)["closes"]
    months = [day[:7] for day in closes]
    assert months == sorted(set(months))
    assert max(closes) == str(INDEX[at].date())
    blank = [day for day in closes if day.startswith(str(month))]
    previous = INDEX[int(INDEX.get_loc(month_end)) - 1]
    assert blank == [str(previous.date())]
    assert closes[blank[0]] == pytest.approx(frame["Close"][previous], rel=1e-5)
    assert min(closes)[:7] == str(INDEX[0].date())[:7]


def test_longer_history_leaves_the_other_price_figures_alone():
    frame = prices(3).assign(**{"Stock Splits": 0.0})
    day = DAYS[860]
    short = frame.loc[pd.Timestamp(day - timedelta(days=400)) :]
    long = table.price_row(frame, INDEX, day)
    cut = table.price_row(short, pd.DatetimeIndex(short.index), day)
    assert len(long.pop("closes")) > len(cut.pop("closes"))
    assert long == cut


def test_prices_reach_back_to_the_oldest_float(go):
    go(Sec())
    stored = (go.root / "prices.jsonl").read_text().splitlines()
    first = min(json.loads(stored[0])["closes"])
    assert date.fromisoformat(first) < AS_OF - timedelta(days=760)


def with_float(page_, value, end=str(AS_OF - timedelta(days=200))):
    row = line(end, value, FILED, form="10-K")
    page_["facts"].setdefault("dei", {})["EntityPublicFloat"] = {
        "units": {"USD": [row]}
    }
    return page_


def test_a_float_that_does_not_fit_leaves_the_value_empty(go):
    price = go.frames["GOOD"]["Close"]
    near = price.loc[: pd.Timestamp(AS_OF - timedelta(days=200))].iloc[-1]
    sec = Sec()
    sec.pages[1] = with_float(report(), 4e6 * near)
    # Five million shares against a hundred times as many public ones.
    sec.pages[2] = with_float(report(), 5e8 * near)
    go.frames["FUND"]["Volume"] = 1e6
    result = go(sec)
    rows = {r["ticker"]: r for r in csv.DictReader((go.root / "table.csv").open())}
    assert rows["GOOD"]["market_cap"] and rows["FUND"]["market_cap"] == ""
    reason = "kept, share count does not fit the public float"
    assert result["left_out"][reason] == 1
    assert result["examples"][reason] == ["FUND"]
    assert result["examples"]["kept, share count implausible"] == ["RARE"]
    assert result["checked_by_float"] == 1 and result["without_float"] == 0


def test_values_without_a_float_are_counted(go):
    result = go(Sec())
    assert result["checked_by_float"] == 0 and result["without_float"] == 1
    assert "no prices" not in result["examples"]


@pytest.mark.parametrize(
    "name, sic, fund",
    [
        ("SPDR GOLD TRUST", "6221", True),
        ("Bitwise Ethereum ETF", "6199", True),
        ("abrdn Gold ETF Trust", "", True),
        ("Fidelity Ethereum Fund", "6199", True),
        ("SOME FUND.", "6199", True),
        ("Blackstone Secured Lending Fund", "", False),
        ("MSC INCOME FUND, INC.", "", False),
        ("Fund Holdings Inc", "6199", False),
        ("Refund", "6199", False),
        ("NETFLIX INC", "7841", False),
        ("NORTHERN TRUST CORP", "6022", False),
        ("CAMDEN PROPERTY TRUST", "6798", False),
    ],
)
def test_funds_are_told_from_companies(name, sic, fund):
    assert table.is_fund(name, sic) is fund


def test_funds_are_left_out_and_named(go):
    sec = Sec()
    sec.about = lambda cik: {"sic": "6221" if cik == 1 else "3571"}
    result = go(sec)
    rows = list(csv.DictReader((go.root / "table.csv").open()))
    assert [r["ticker"] for r in rows] == ["RARE"]
    assert result["left_out"]["fund"] == 1
    assert result["examples"]["fund"] == ["GOOD"]


def test_only_forty_examples_are_named(go):
    sec = Sec()
    rows = [(100 + i, f"E{i:02d}") for i in range(41)]
    sec.listings = lambda: [
        {"cik": c, "name": f"{t} ETF", "ticker": t, "exchange": "NYSE"} for c, t in rows
    ]
    sec.pages = dict.fromkeys((c for c, _ in rows))
    go.frames.update({t: prices(0) for _, t in rows})
    result = go(sec)
    assert result["left_out"]["fund"] == 41
    assert result["examples"]["fund"] == [t for _, t in rows[:40]]


def moved(monkeypatch, go):
    """GOOD reports under number 1 since a day, and under number 8 before it."""
    day = date.fromisoformat(FILED) + timedelta(days=1)
    monkeypatch.setattr(table, "PREDECESSORS", {1: (8, day)})
    sec = Sec()
    year_ago = str(date.fromisoformat(END) - timedelta(days=364))
    new = page(
        Assets=[line(END, 6e8, FILED, form="10-Q")],
        EntityCommonStockSharesOutstanding=[line(END, 5e6, FILED, form="10-Q")],
    )
    old = report()
    old["facts"]["us-gaap"]["Assets"]["units"]["USD"] += [
        line(year_ago, 4e8, FILED, form="10-K"),
        # Filed by the old company after the move, as a subsidiary.
        line(END, 1.0, str(day), form="10-Q"),
    ]
    old["facts"]["dei"] = {}
    sec.pages[1], sec.pages[8] = new, old
    return sec


def test_a_new_number_keeps_the_old_history(go, monkeypatch):
    sec = moved(monkeypatch, go)
    result = go(sec)
    good = next(csv.DictReader((go.root / "table.csv").open()))
    assert float(good["assets"]) == 6e8 and float(good["assets_before"]) == 4e8
    assert float(good["net_income"]) == 5e7 and float(good["market_cap"]) > 0
    assert sec.asked == [1, 8, 2, 5]
    assert result["short_history"] == ["RARE"]


def test_a_missing_old_history_stops_the_build(go, monkeypatch):
    sec = moved(monkeypatch, go)
    sec.pages[8] = None
    with pytest.raises(ValueError, match="old number 8"):
        go(sec)


def test_listed_and_small_companies_are_not_reported_as_short(go, monkeypatch):
    monkeypatch.setattr(table, "PREDECESSORS", {1: (8, date(2000, 1, 1))})
    go.frames["RARE"]["Volume"] = 5e4
    sec = Sec()
    sec.pages[8] = report()
    result = go(sec)
    rows = {r["ticker"]: r for r in csv.DictReader((go.root / "table.csv").open())}
    assert rows["RARE"]["group"] == "small" and rows["RARE"]["assets_before"] == ""
    assert rows["GOOD"]["assets_before"] == ""
    assert result["short_history"] == []


def test_exxon_is_joined_to_its_old_number():
    assert table.PREDECESSORS[2115436] == (34088, date(2026, 7, 1))


def published(count=15):
    return {f"C{i:02d}": 300e9 for i in range(count)}


def compared(values, reference=None, others=300e9, **options):
    reference = published() if reference is None else reference
    found = {t: values.get(t, others) for t in reference}
    rows = [{"ticker": t, "market_cap": v} for t, v in found.items() if v != "gone"]
    frame = pd.DataFrame(rows, columns=["ticker", "market_cap"])
    return check.against(frame, reference, **options)


def test_check_allows_a_few_failures_and_names_all_of_them():
    assert compared({}) == check.Check([], [])
    # Exactly the factor still passes, in both directions.
    edge = {f"C{i:02d}": 450e9 for i in range(4)}
    edge |= {f"C{i:02d}": 200e9 for i in range(4, 8)}
    assert compared(edge) == check.Check([], [])
    three = {"C00": 451e9, "C01": 199e9, "C02": None}
    few = compared(three)
    assert few.problems == [] and len(few.failed) == 3
    assert few.failed[0] == "C00 (table 451.00 billion, published 300.00 billion)"
    many = compared(three | {"C03": "gone"})
    [problem] = many.problems
    assert all(name in problem for name in ("C00", "C01", "C02 (no market value"))
    assert "C03 (not in table" in problem and len(many.failed) == 4


def test_one_value_far_off_is_a_problem_by_itself():
    assert compared({"C00": 1500e9, "C01": 60e9}).problems == []
    for value in (1501e9, 59e9):
        [problem] = compared({"C00": value}).problems
        assert problem.startswith("Far off: C00")


def test_a_move_of_the_whole_market_is_no_fault():
    for move in (0.67, 0.8, 1.2, 1.49):
        assert compared({}, others=300e9 * move) == check.Check([], [])
    # One company that did not move with the rest now stands out.
    assert len(compared({"C00": 300e9}, others=150e9).failed) == 1
    for move in (0.66, 1.51):
        [problem] = compared({}, others=300e9 * move).problems
        assert "times the published" in problem


@pytest.mark.parametrize("found", [None, "gone", 300e9, 450e9, 200e9])
def test_a_known_trap_may_be_empty_or_must_match(found):
    reference = published() | {"EE": 300e9}
    result = compared({"EE": found}, reference, may_be_empty=["EE"])
    assert result == check.Check([], [])


@pytest.mark.parametrize("found", [451e9, 199e9])
def test_a_trap_with_a_wrong_value_stops_the_table(found):
    reference = published() | {"EE": 300e9}
    wrong = compared({"EE": found}, reference, may_be_empty=["EE"])
    [failed] = wrong.failed
    assert failed.startswith("EE (table")
    assert wrong.problems == [f"A known trap got through: {failed}"]


def test_traps_do_not_move_the_middle():
    traps = [f"T{i:02d}" for i in range(20)]
    reference = published() | dict.fromkeys(traps, 300e9)
    # Twenty wrong traps would drag a shared middle far away from the good values.
    found = compared(dict.fromkeys(traps, 30e9), reference, may_be_empty=traps)
    assert len(found.failed) == 20 and len(found.problems) == 20


def test_check_needs_fifteen_good_references():
    assert compared({}, published(15)).problems == []
    short = compared({}, published(14) | {"EE": 1e9}, may_be_empty=["EE"])
    assert any("Only 14" in problem for problem in short.problems)
    with pytest.raises(ValueError, match="NOPE"):
        compared({}, published(), may_be_empty=["NOPE"])
    frame = pd.DataFrame({"ticker": ["A"], "market_cap": [""]})
    with pytest.raises(ValueError, match="Bad published value"):
        check.against(frame, {"A": 0.0})
    with pytest.raises(ValueError, match="twice"):
        check.against(pd.concat([frame, frame]), {"A": 1e9})


def test_a_short_check_builds_only_the_named_companies(go):
    sec = Sec()

    def only(names):
        return table.build(go.root, edgar=sec, clock=go.moment, only=names)

    result = only(["GOOD", "GONE"])
    rows = list(csv.DictReader((go.root / "table.csv").open()))
    assert [r["ticker"] for r in rows] == ["GOOD"]
    assert result["listed"] == 2 and result["companies"] == 1
    assert result["problems"] == ["1 companies have no prices"]
    assert sorted(set(go.asked)) == ["GONE", "GOOD"] and sec.asked == [1]
    # The folder can go on to more companies, and back to fewer.
    assert go(sec)["companies"] == 2
    assert only(["RARE"])["companies"] == 1
    with pytest.raises(ValueError, match="NOPE"):
        only(["GOOD", "NOPE"])


DISAGREE = (None, "share counts disagree")


@pytest.mark.parametrize("public", [None, 100.0])
def test_a_much_larger_count_stops_a_smaller_one(public):
    day = date(2023, 6, 1)
    assert shares(counted(100, 150), day, {}, public) == (100, "")
    assert shares(counted(100, 151), day, {}, public) == DISAGREE


def test_a_count_outside_the_float_speaks_unless_typed_in_another_unit():
    day = date(2023, 6, 1)
    assert shares(counted(50_000, 100), day, {}, 100.0) == DISAGREE
    assert shares(counted(50_001, 100), day, {}, 100.0) == (100, "")


def real(cover, average, issued=None):
    tags = {
        "EntityCommonStockSharesOutstanding": [line("2026-03-17", cover, "2026-03-19")],
        "WeightedAverageNumberOfSharesOutstandingBasic": [
            line("2025-12-31", average, "2026-03-19", "2025-01-01", "10-K")
        ],
    }
    if issued:
        issued = [line("2025-12-31", issued, "2026-03-19", form="10-K")]
        tags["CommonStockSharesOutstanding"] = issued
    return read(**tags)


def test_real_counts_that_contradict_each_other_give_no_value():
    day = date(2026, 4, 15)
    # Damora after a merger: the float is older than the new shares.
    damora = real(60_303_212, 1_363_005, 1_597_321)
    assert shares(damora, day, {}, 4_400_000 / 3.5) == DISAGREE
    # TPG and Flowco count one class in one place and all of them in another.
    assert shares(real(171e6, 386e6), day, {}, 150e6) == DISAGREE
    assert shares(real(44e6, 91e6), day, {}, 30e6) == DISAGREE
    # McDonald's files its averages in millions.
    mcd = real(705_784_744, 706.6)
    assert shares(mcd, day, {}, 714e6) == (705_784_744, "")


def test_basic_counts_come_before_diluted_ones():
    tags = {
        name: [line("2022-12-31", value, "2023-02-20", "2022-01-01", "10-K")]
        for name, value in (
            ("WeightedAverageNumberOfDilutedSharesOutstanding", 110),
            ("WeightedAverageNumberOfSharesOutstandingBasic", 100),
        )
    }
    assert shares(read(**tags), date(2023, 6, 1), {}, 100.0) == (100, "")


def test_a_split_on_the_cover_day_is_already_counted():
    day = date(2023, 6, 1)
    assert shares(counted(100), day, {date(2023, 2, 10): 2.0}) == (100, "")
    assert shares(counted(100), day, {date(2023, 2, 11): 2.0}) == (200, "")


def test_prices_keep_later_splits_and_closes_without_dividends():
    frame = prices(3)
    frame["Adj Close"] = frame["Close"] * 0.5
    frame["Stock Splits"] = 0.0
    frame.loc[INDEX[870], "Stock Splits"] = 2.0
    row = shown(frame)
    assert row["splits"] == {str(INDEX[870].date()): 2.0}
    assert row["closes"][str(AS_OF)] == pytest.approx(
        frame["Close"].iloc[860], rel=1e-5
    )


END_DAY = date(2022, 12, 31)


def split_up(
    own=None, both=None, theirs=None, redeemable=None, ni=None, pl=None, worth=None
):
    def level(value):
        return [line(str(END_DAY), value, "2023-02-20", form="10-K")]

    def year(value):
        return [line(str(END_DAY), value, "2023-02-20", "2022-01-01", "10-K")]

    tags = {"Assets": level(1000)}
    both_name = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
    for name, value in (
        ("StockholdersEquity", own),
        (both_name, both),
        ("MinorityInterest", theirs),
        ("RedeemableNoncontrollingInterestEquityCarryingAmount", redeemable),
    ):
        if value is not None:
            tags[name] = level(value)
    for name, value in (("NetIncomeLoss", ni), ("ProfitLoss", pl)):
        if value is not None:
            tags[name] = year(value)
    return others_own_much(read(**tags), date(2023, 6, 1), END_DAY, worth)


@pytest.mark.parametrize(
    "sheet, much",
    [
        # A quarter of all equity is still allowed.
        ({"own": 75, "theirs": 25}, False),
        ({"own": 74, "theirs": 26}, True),
        ({"both": 100, "theirs": 25}, False),
        ({"both": 100, "theirs": 26}, True),
        ({"own": 70, "theirs": 15, "redeemable": 15}, True),
        ({"own": 70, "redeemable": 30}, True),
        # Buybacks used up the equity, and the part of others is small next to the value.
        ({"own": -50, "theirs": 20, "worth": 181}, False),
        ({"own": -50, "theirs": 20, "worth": 180}, True),
        # No sound whole to compare with.
        ({"own": -50, "theirs": 20}, True),
        ({"own": -20, "theirs": 20}, True),
        ({"theirs": 5}, True),
        ({"own": -50, "theirs": 0}, False),
        ({"own": 100}, False),
        # Profit of the whole, and the part that the listed company keeps.
        ({"ni": 75, "pl": 100}, False),
        ({"ni": 74, "pl": 100}, True),
        ({"ni": -74, "pl": -100}, True),
        ({"ni": -75, "pl": -100}, False),
        # 1% of assets is the least profit that is split.
        ({"ni": 1, "pl": 10}, True),
        ({"ni": 1, "pl": 9}, False),
        ({"ni": 100}, False),
        ({"pl": 100}, False),
    ],
)
def test_others_own_much_of_it(sheet, much):
    assert split_up(**sheet) is much


def test_years_of_buybacks_do_not_empty_the_value(go):
    sec = Sec()
    sec.pages[1] = report(equity=-1e7)
    sec.pages[1]["facts"]["us-gaap"]["MinorityInterest"] = {
        "units": {"USD": [line(END, 4e7, FILED, form="10-K")]}
    }
    go(sec)
    good = next(csv.DictReader((go.root / "table.csv").open()))
    assert float(good["market_cap"]) > 4e8 and float(good["equity"]) == -1e7


def test_a_company_that_others_largely_own_has_no_value(go):
    sec = Sec()
    sec.pages[1]["facts"]["us-gaap"]["MinorityInterest"] = {
        "units": {"USD": [line(END, 9e7, FILED, form="10-K")]}
    }
    result = go(sec)
    good = next(csv.DictReader((go.root / "table.csv").open()))
    assert good["market_cap"] == "" and float(good["equity"]) == 2e8
    assert result["examples"]["kept, others own much of it"] == ["GOOD"]


@pytest.mark.parametrize("times, kept", [(19, True), (21, False)])
def test_a_value_far_below_the_books_is_refused(go, times, kept):
    sec = Sec()
    value = 5e6 * go.frames["GOOD"]["Close"].iloc[860]
    sec.pages[1] = report(equity=times * value)
    go(sec)
    good = next(csv.DictReader((go.root / "table.csv").open()))
    assert bool(good["market_cap"]) is kept


@pytest.mark.parametrize("count, kept", [(3.9e6, False), (4.1e6, True)])
def test_a_value_below_four_days_of_trading_is_refused(go, count, kept):
    sec = Sec()
    # A million shares change hands each day, and the price barely moves in between.
    sec.pages[1] = report(count, 1e6)
    go.frames["GOOD"].loc[:, ["Open", "High", "Low", "Close", "Adj Close"]] = 100.0
    go(sec)
    good = next(csv.DictReader((go.root / "table.csv").open()))
    assert bool(good["market_cap"]) is kept
