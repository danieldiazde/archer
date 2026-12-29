"""Tests from a form: a made-up SEC, and a made-up market with planted effects."""

import json
import shutil
import zlib
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError
from test_fair import (
    DAYS,
    INDEX,
    LARGE,
    MIDDLE,
    Page,
    drifted,
    lines,
    notice,
    prices,
    row_of,
    serve,
)
from test_idea_check import card

from archer import sessions
from archer.events import bench, crowd, earnings, fair, form
from archer.events.edgar import Edgar
from archer.ideas.check import counted as counted_by_card

BASIC = {
    "name": "two-signs",
    "registered": "2026-12-28",
    "question": "Do stocks fall after picnics?",
    "why": "Nobody reads about picnics.",
    "signs": {"auditor": ["8-K 4.01"], "shelf": ["S-3", "S-3ASR"]},
    "quiet_days": 120,
    "hold": 21,
    "direction": None,
}


def the_form(**changes) -> form.Form:
    return form.Form.model_validate(BASIC | changes)


# The form.


@pytest.mark.parametrize(
    "wrong",
    [
        {"name": "Two Signs"},
        {"name": "../escape"},
        {"registered": "28.12.2026"},
        {"signs": {}},
        {"signs": {"empty": []}},
        # 21 sessions take a month, so cases of one company would overlap.
        {"quiet_days": 33},
        {"quiet_days": 95, "hold": 63},
        {"signs": {"one": ["S-3", "S-4"], "two": ["S-4", "S-3"]}},
        {"signs": {"typo": ["8-K 4.2"]}},
        {"signs": {"letters": ["CORRESP"]}},
        {"signs": {"insiders": ["4"]}},
        {"quiet_days": 366},
        {"hold": 20},
        {"hold": [5, 21]},
        {"direction": "both"},
        {"best_size": "small"},
    ],
)
def test_a_form_that_leaves_room_is_refused(wrong):
    with pytest.raises(ValidationError):
        the_form(**wrong)


def test_the_fingerprint_is_about_the_test_and_not_about_its_words():
    mark = the_form().fingerprint()
    same = [
        {"name": "other", "question": "Other words?", "registered": "2027-01-01"},
        {"signs": {"b": ["S-3ASR", "S-3"], "a": ["8-K 4.01"]}},
    ]
    assert all(the_form(**change).fingerprint() == mark for change in same)
    others = [
        {"signs": {"auditor": ["8-K 4.01"]}},
        {"signs": {"auditor": ["8-K 4.01", "S-3"], "shelf": ["S-3ASR"]}},
        {"quiet_days": 119},
        {"hold": 63},
        {"direction": "avoid"},
    ]
    marks = {the_form(**change).fingerprint() for change in others}
    assert len(marks) == len(others) and mark not in marks


def test_a_form_has_to_bear_the_name_of_its_file(tmp_path):
    path = tmp_path / "two-signs.json"
    path.write_text(json.dumps(BASIC))
    assert form.read_form(path) == the_form()
    other = tmp_path / "three-signs.json"
    other.write_text(json.dumps(BASIC))
    with pytest.raises(ValueError, match="calls itself two-signs"):
        form.read_form(other)
    path.write_text(json.dumps(BASIC | {"registered": "2026-02-30"}))
    with pytest.raises(ValueError):
        form.read_form(path)


# The filings.


@pytest.mark.parametrize(
    ("kind", "items", "found"),
    [
        ("8-K", "2.02,9.01", ["8-K 2.02", "8-K 9.01"]),
        # The numbers of before August 2004 mean something else.
        ("8-K", "5,7", []),
        ("8-K", "", []),
        ("8-K/A", "4.01", ["8-K/A"]),
        ("NT 10-K", "", ["NT 10-K"]),
        ("SCHEDULE 13D", "", ["SCHEDULE 13D"]),
        ("S-3ASR", "", ["S-3ASR"]),
        ("424B5", "", ["424B5"]),
        # Letters carry a date weeks before they become public.
        ("CORRESP", "", []),
        ("UPLOAD", "", []),
        ("DRSLTR", "", []),
        ("4", "", []),
        ("4/A", "", []),
        ("424B2", "", []),
    ],
)
def test_what_a_filing_counts_as(kind, items, found):
    assert form.kinds_of(kind, items) == found


OLD_DAYS = ("2004-01-05", "2002-05-06")


class Pages:
    """Company pages with an older list, as the SEC serves them."""

    def __init__(self):
        self.asked = []

    def get(self, url):
        self.asked.append(url)
        if url.endswith("CIK0000000001-submissions-001.json"):
            old = [("S-3", day, "", f"{day}T15:00:00.000Z") for day in OLD_DAYS]
            return Page(self.table(old))
        recent = [
            ("8-K", "2020-03-02", "4.01,9.01", "2020-03-02T21:05:00.000Z"),
            ("8-K", "2020-03-02", "4.01", "2020-03-02T14:00:00.000Z"),
            # Dated on a Friday, though it came in on Monday morning.
            ("S-3", "2019-06-28", "", "2019-07-01T13:30:00.000Z"),
            # Three in the morning in London is still the day before in New York.
            ("S-4", "2019-01-10", "", "2019-01-11T03:00:00.000Z"),
            # Some old filings have no time.
            ("S-8", "2018-05-04", "", ""),
            ("CORRESP", "2019-06-01", "", "2019-06-01T12:00:00.000Z"),
        ]
        files = [{"name": "CIK0000000001-submissions-001.json"}]
        filings = {"recent": self.table(recent), "files": files}
        return Page({"sic": "2834", "filings": filings})

    def table(self, rows):
        columns = ("form", "filingDate", "items", "acceptanceDateTime")
        return {name: [row[i] for row in rows] for i, name in enumerate(columns)}


def test_a_page_keeps_the_days_of_all_filings(tmp_path, monkeypatch):
    edgar = serve(monkeypatch, Pages())
    lines(tmp_path / "companies.jsonl", [{"cik": 1, "ticker": "ONE", "name": "One"}])
    (tmp_path / "prices").mkdir()
    (tmp_path / "prices" / "ONE.csv").write_text("")
    (tmp_path / "priced.json").write_text("{}")
    assert isinstance(edgar, Edgar)
    assert form.read_pages(edgar, tmp_path)["left"] == 0
    row = json.loads((tmp_path / "industries.jsonl").read_text())
    assert row == {
        "cik": 1,
        "ticker": "ONE",
        "sic": "2834",
        "fund": False,
        "note": None,
        # A filing from before 2003 is not needed.
        "filings": {
            "8-K 4.01": ["2020-03-02"],
            "8-K 9.01": ["2020-03-02"],
            "S-3": ["2004-01-05", "2019-07-01"],
            "S-4": ["2019-01-10"],
            "S-8": ["2018-05-04"],
        },
    }


def test_only_a_filing_after_quiet_days_counts():
    day = date(2010, 3, 1)
    days = [str(day + timedelta(days=d)) for d in (0, 91, 183, 184, 276)]
    pages = [
        {"ticker": "A", "filings": {"S-3": days}},
        {"ticker": "B", "filings": {"S-3": days[:1], "S-3ASR": days[1:2]}},
        {"ticker": "C", "filings": {"S-4": days}},
        # A page that could not be read has no filings.
        {"ticker": "D"},
    ]
    found = form.cases(pages, ["S-3", "S-3ASR"], 91)
    # 92 days after the last one is new, 91 is not. One that does not count still ends
    # the quiet: the second one is why the third is new only by a day.
    assert list(found.itertuples(index=False, name=None)) == [
        ("A", days[0]),
        ("A", days[2]),
        ("A", days[4]),
        ("B", days[0]),
    ]


def test_the_first_months_of_the_item_numbers_do_not_count():
    """Nobody knows whether a company filed the same before the numbers existed."""
    days = ["2004-08-23", "2004-12-21", "2005-06-01"]
    pages = [
        {"ticker": t, "filings": {"8-K 4.01": [day]}} for t, day in enumerate(days)
    ]
    assert form.cases(pages, ["8-K 4.01"], 120)["filed"].tolist() == [days[2]]
    pages = [{"ticker": "A", "filings": {"S-3": ["2004-08-24"]}}]
    assert len(form.cases(pages, ["S-3"], 120)) == 1
    # An older filing of another kind does not open the closed months.
    pages[0]["filings"] |= {"S-3": ["2004-02-02"], "8-K 4.01": ["2004-10-01"]}
    assert form.cases(pages, ["S-3", "8-K 4.01"], 120).empty


@pytest.mark.parametrize("hold", form.COVERS)
def test_the_quiet_days_cover_the_holding_time(hold):
    """The last day before the exit is still quiet, over any holidays."""
    days = [day for year in range(2003, 2027) for day in sessions._year(year)]
    pairs = zip(days, days[hold:], strict=False)
    assert max((later - day).days - 1 for day, later in pairs) == form.COVERS[hold]


@pytest.mark.parametrize(
    ("other", "day", "counts"),
    [
        # A drift after a late notice is known, and it lasts three months.
        ("NT 10-Q", "2010-03-01", False),
        ("NT 10-K", "2009-11-30", False),
        ("NT 10-K", "2009-11-29", True),
        ("NT 10-K", "2010-03-02", True),
        ("8-K 2.02", "2010-03-01", False),
        ("8-K 2.02", "2010-02-28", True),
        ("S-8", "2010-03-01", True),
    ],
)
def test_a_case_that_a_known_sign_explains_does_not_count(other, day, counts):
    page = {"ticker": "A", "filings": {"8-K 7.01": ["2010-03-01"], other: [day]}}
    assert len(form.cases([page], ["8-K 7.01"], 120)) == counts
    # The known sign itself can be looked at, and the proof has to see all of it.
    assert len(form.cases([page], [other], 120)) == 1
    assert len(form.cases([page], ["8-K 7.01"], 120, known={})) == 1


def test_a_case_starts_after_its_filing_date():
    friday = date(2019, 3, 1)
    days = [str(friday + timedelta(days=d)) for d in range(4)]
    found = pd.DataFrame({"ticker": list("ABCD"), "filed": days})
    placed = form._placed(found, INDEX, date.min, date.max)
    at = row_of(friday)
    # The trade is at the open after `at`: on Monday, and for Monday's on Tuesday.
    assert placed["at"].tolist() == [at, at, at, at + 1]
    twice = pd.DataFrame({"ticker": ["A", "A"], "filed": days[1:3]})
    assert len(form._placed(twice, INDEX, date.min, date.max)) == 1
    inside = form._placed(found, INDEX, date(2019, 3, 2), date(2019, 3, 3))
    assert inside["ticker"].tolist() == ["B", "C"]


# A whole made-up market.

STOCKS = [f"S{i:03d}" for i in range(90)]
# One of them trades too little for a test, and one too little to be counted.
THIN, DUST = "THIN", "DUST"
# A fund files and moves, but it is no company.
FUND = "FUND"
LOSS = 0.09


def moments(shift, every=300):
    for i, name in enumerate(STOCKS):
        day = date(2004, 1, 20) + timedelta(days=(i * 37 + shift) % every)
        while day <= DAYS[-1]:
            yield i, name, day
            day += timedelta(days=every)


@pytest.fixture(scope="module", autouse=True)
def small_world():
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(form, "DRAWS", 400)
        patch.setattr(form, "FEWEST", 1)
        patch.setattr(bench, "STOCKS_LEAST", 40)
        patch.setattr(bench, "PER_NUMBER", 5)
        yield


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    """Four signs. `8-K 4.01` is followed by a loss, `S-3` by nothing, `8-K 8.01` by a
    loss that ends with 2014, and `S-4` by a gain. The notices of late reports are also
    in the list of an older study."""
    root = tmp_path_factory.mktemp("market")
    steps = {name: np.zeros(len(DAYS)) for name in STOCKS}
    filings = {name: {} for name in [*STOCKS, THIN, DUST, FUND]}

    def plant(kind, shift, effect, every=300):
        for _, name, day in moments(shift, every):
            filings[name].setdefault(kind, []).append(str(day))
            at = row_of(day)
            steps[name][at + 1 : at + 22] += effect(day) / 21

    plant("8-K 4.01", 0, lambda day: -LOSS)
    plant("S-3", 100, lambda day: 0.0)
    plant("8-K 8.01", 160, lambda day: -LOSS if day.year < 2015 else 0.0)
    plant("S-4", 230, lambda day: LOSS)
    plant("NT 10-K", 60, lambda day: 0.0, every=400)
    for name in (THIN, DUST, FUND):
        filings[name]["S-3"] = ["2010-03-01"]
    frames = {"SPY": prices(1, spread=0.0005)}
    for i, name in enumerate(STOCKS):
        frames[name] = drifted(prices(100 + i, MIDDLE if i % 2 else LARGE), steps[name])
    frames[THIN], frames[DUST] = prices(5, 1e6), prices(6, 1e5)
    frames[FUND] = prices(7)
    (root / "prices").mkdir()
    for name, frame in frames.items():
        frame.to_csv(root / "prices" / f"{name}.csv")
    (root / "through.txt").write_text(str(DAYS[-1]))
    (root / "priced.json").write_text("{}")
    companies = [{"cik": i, "ticker": n, "name": n} for i, n in enumerate(filings)]
    lines(root / "companies.jsonl", companies)
    lines(
        root / "industries.jsonl",
        [
            fair.described(c, ("2834", "6021")[c["cik"] % 4 // 2], None)
            | {"filings": filings[c["ticker"]], "fund": c["ticker"] == FUND}
            for c in companies
        ],
    )
    return root


@pytest.fixture(scope="module")
def counted(root):
    return form.catalogue(root)


def test_the_catalogue_counts_by_year_and_group(root, counted):
    assert counted["through"] == str(DAYS[-1]) and counted["companies"] == 92
    assert counted["years"] == [str(year) for year in range(2004, 2022)]
    shelf = counted["kinds"]["S-3"]["candidates"]
    assert list(shelf) == ["tiny", "small", "middle", "large"]
    # Every stock files once in 300 days. A late notice shortly before explains some of
    # these cases. The thin stocks add a single one, and the fund none.
    late = {p["ticker"]: p["filings"].get("NT 10-K", []) for p in form_pages(root)}
    everything = [
        day.year
        for _, name, day in moments(100)
        if not any(0 <= (day - date.fromisoformat(x)).days <= 91 for x in late[name])
    ]
    assert 500 < len(everything) < len(list(moments(100)))
    total = [everything.count(int(year)) for year in counted["years"]]
    assert [sum(x) for x in zip(shelf["middle"], shelf["large"], strict=True)] == total
    assert sum(shelf["small"]) == 0
    assert shelf["tiny"] == [int(year == "2010") for year in counted["years"]]


def by_part(table, years):
    """The number of cases until 2014 and since 2015."""
    recent = [int(year) >= 2015 for year in years]
    rows = [
        (n, new) for row in table.values() for n, new in zip(row, recent, strict=True)
    ]
    return tuple(sum(n for n, new in rows if new is part) for part in (False, True))


def test_the_usable_cases_are_exactly_those_that_a_test_counts(counted, judged):
    for sign, line in judged["signs"].items():
        (kind,) = FOUR[sign]
        usable = by_part(counted["kinds"][kind]["usable"]["21"], counted["years"])
        assert usable[0] == line["older"]["events"]
        if line["recent"]:
            assert usable[1] == line["recent"]["events"]


def test_a_candidate_is_not_always_a_usable_case(counted):
    line = counted["kinds"]["S-3"]
    assert list(line["usable"]) == ["5", "21", "63"]
    seen = {hold: by_part(t, counted["years"]) for hold, t in line["usable"].items()}
    tested = {g: row for g, row in line["candidates"].items() if g != "tiny"}
    seen["all"] = by_part(tested, counted["years"])
    for part in (0, 1):
        # The longer the time, the more cases do not end before the part does.
        in_order = [seen[name][part] for name in ("63", "21", "5", "all")]
        assert in_order == sorted(in_order) and in_order[0] < in_order[-1]
    last = counted["years"].index("2014")
    assert sum(row[last] for row in line["usable"]["63"].values()) < sum(
        row[last] for row in tested.values()
    )
    # A stock that trades too little for a test has candidates and no usable case.
    assert "tiny" not in line["usable"]["5"] and sum(line["candidates"]["tiny"]) == 1


def test_filings_that_come_together_are_found():
    days = ["2010-01-01", "2010-07-01", "2011-01-01", "2011-07-01"]
    # On the same day, 120 days before, 121 days before, and a day after.
    other = ["2010-01-01", "2010-03-03", "2010-09-02", "2011-07-02"]
    pages = {"A": {"filings": {"M": days, "B": other, "Z": other, "RARE": other}}}
    rows = pd.DataFrame({"ticker": "A", "filed": days, "kind": "M"})
    found = form._interrupted(rows, "M", ["B", "M", "Z"], pages)
    # Of two on one day, the first in the alphabet keeps the case.
    assert found == {"B": [0, 1], "Z": [1]}


def histories(rng, kinds):
    """Companies that change their habits, and that differ from group to group."""
    pages, group = {}, {}
    for number in range(40):
        name = f"T{number}"
        group[name] = ["large", "middle", "small"][number % 3]
        filings = {kind: set() for kind in kinds}
        for first in (date(2003, 6, 1), date(2009, 1, 1), date(2016, 1, 1)):
            together = rng.random() < 0.5
            gaps = rng.integers(1, rng.choice([60, 200, 900]), size=12).cumsum()
            for kind in kinds:
                if not together:
                    gaps = rng.integers(1, rng.choice([60, 200, 900]), size=12).cumsum()
                filings[kind] |= {str(first + timedelta(days=int(g))) for g in gaps}
        pages[name] = {
            "ticker": name,
            "filings": {kind: sorted(days) for kind, days in filings.items()},
        }
    return pages, group


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("kinds", [["S-3", "S-3ASR", "424B5"], ["S-3", "8-K 5.05"]])
def test_the_count_for_several_kinds_is_never_too_high(seed, kinds):
    """In every group and in any years, whatever the companies do."""
    rng = np.random.default_rng(seed)
    pages, group = histories(rng, kinds)

    def found(sign):
        table = form.cases(pages.values(), sign, form.QUIET)
        table = table[table["filed"] >= "2004"].assign(kind=sign[0])
        # Whether a return is known depends on the stock and the day alone.
        day = table["ticker"] + table["filed"]
        good = [zlib.crc32(x.encode()) % 4 > 0 for x in day]
        return table.assign(group=table["ticker"].map(group), good=good)

    placed = pd.concat([found([kind]) for kind in kinds], ignore_index=True)
    usable = pd.DataFrame({hold: placed["good"] for hold in form.COVERS})
    years = [str(year) for year in range(2004, 2026)]
    tables = form.tables_of(placed, usable, pages, years)
    catalogue = {"through": "2025-06-30", "years": years, "kinds": tables}
    exact = found(kinds)
    exact = exact[exact["good"]]
    above = 0
    for first, last in ((2004, 2004), (2004, 2024), (2005, 2012), (2015, 2024)):
        for deep, name in enumerate(("large", "middle", "small"), start=1):
            asked = card(
                filings=kinds, group=name, test_from=first, test_to=last, seen_from=None,
                seen_to=None, effect_bp=None, effect_sessions=None, effect_from=None,
            )  # fmt: skip
            got = counted_by_card(asked, catalogue, date(2025, 7, 1)).cases_a_year
            inside = exact["filed"].str[:4].astype(int).between(first, last)
            groups = ("large", "middle", "small")[:deep]
            true = (inside & exact["group"].isin(groups)).sum() / (last - first + 1)
            assert got <= max(true, 0.01) + 1e-9
            above += got > 0.01
    assert above > 6


def test_the_catalogue_remembers_which_stocks_can_be_tested(root, counted):
    liquid = json.loads((root / "liquid.json").read_text())
    assert liquid == sorted([*STOCKS, FUND, earnings.MARKET])


def test_the_catalogue_does_not_know_how_large_a_return_is(root, counted, tmp_path):
    """Prices that go elsewhere give the same table, apart from the digest."""
    changed = other_prices(root, tmp_path / "market", since="2002")
    table = form.catalogue(changed)
    assert table["kinds"] == counted["kinds"]
    assert table["inputs"] != counted["inputs"]


def other_prices(root, folder, since):
    """The same market, in which every stock takes another way from a day on."""
    shutil.copytree(root, folder)
    rng = np.random.default_rng(3)
    for path in (folder / "prices").glob("*.csv"):
        frame = pd.read_csv(
            path, index_col=0, parse_dates=True, float_precision="round_trip"
        )
        way = np.exp(rng.normal(0, 0.01, len(frame)).cumsum())
        way = np.where(frame.index >= since, way, 1.0)
        for name in earnings.PRICES:
            frame[name] *= way
        frame["Volume"] /= way
        frame.to_csv(path)
    return folder


def form_pages(root):
    return [json.loads(x) for x in (root / "industries.jsonl").open()]


FOUR = {
    "loss": ["8-K 4.01"],
    "nothing": ["S-3"],
    "past": ["8-K 8.01"],
    "gain": ["S-4"],
}


@pytest.fixture(scope="module")
def judged(root, counted):
    return form.run(root, the_form(signs=FOUR), {})


def test_planted_effects_are_found_and_the_way_is_chosen(judged):
    signs = judged["signs"]
    assert {name: line["verdict"] for name, line in signs.items()} == {
        "loss": "pass",
        "nothing": "nothing found",
        "past": "not repeated",
        # Survivors make a reason to buy look good, so it is never more than a lead.
        "gain": "lead",
    }
    assert signs["loss"]["direction"] == "avoid" and signs["gain"]["direction"] == "buy"
    # 9% in log terms. The first open already has a part of it, and in so small a market
    # every stock is also part of its own comparison.
    assert signs["loss"]["recent"]["main_bp"] == pytest.approx(700, abs=100)
    assert judged["verdict"] == "pass"


def test_the_recent_years_open_only_for_what_passed_before(judged):
    assert sorted(judged["opened"]) == ["gain", "loss", "past"]
    assert judged["signs"]["nothing"]["recent"] is None
    assert judged["limit"] == pytest.approx(0.025 / 3)
    assert judged["opened_kinds"] == ["8-K 4.01", "8-K 8.01", "S-4"]


def test_opened_signs_share_the_limit(root, counted, monkeypatch):
    asked = []
    real = bench.judge

    def watch(signals, data, index, plan, **more):
        asked.append((index[0].year, plan.kind, plan.luck))
        return real(signals, data, index, plan, **more)

    monkeypatch.setattr(bench, "judge", watch)
    two = {"loss": ["8-K 4.01"], "past": ["8-K 8.01"]}
    form.run(root, the_form(signs=two), {})
    assert [x[1:] for x in asked] == [("avoid", 0.025)] * 2 + [("avoid", 0.0125)] * 2
    assert asked[0][0] < 2005 and asked[2][0] > 2010


# The two parts of a test. The turn of the year 2014 is the only border.

NEW_YEAR = date(2014, 12, 31)


@pytest.mark.parametrize("hold", form.COVERS)
def test_no_session_belongs_to_the_search_and_to_the_confirmation(root, counted, hold):
    """One stock files on every day around the border, holidays included."""
    border = row_of(NEW_YEAR)
    assert DAYS[border] == NEW_YEAR and DAYS[border + 1] == date(2015, 1, 2)
    days = pd.date_range("2014-08-01", "2015-02-28").strftime("%Y-%m-%d")
    found = pd.DataFrame({"ticker": STOCKS[0], "filed": days})
    pages = form_pages(root)
    held = {}
    for part in (form.SEARCH, form.RECENT):
        table = form._Market(root, pages, part, hold).values(found, hold)
        at = [row_of(date.fromisoformat(day)) for day in table["session"]]
        # Bought at the open after `at`, and sold at the close `hold` sessions after it.
        held[part] = (min(at) + 1, max(at) + hold)
    # The last case of the search ends with the last close of 2014. One session later
    # would already be too late. The first of the confirmation is a filing of New Year.
    assert held[form.SEARCH][1] == border
    assert held[form.RECENT][0] == border + 1


def test_prices_since_2015_change_nothing_in_the_search(root, counted, tmp_path):
    changed = other_prices(root, tmp_path / "market", since="2015")
    pages = form_pages(root)
    before = form._Market(root, pages, form.SEARCH, *form.COVERS)
    after = form._Market(changed, pages, form.SEARCH, *form.COVERS)
    assert before.index[-1].date() == NEW_YEAR
    for name, table in before.data.items():
        np.testing.assert_array_equal(table, after.data[name])
    one = the_form(signs={"nothing": ["S-3"]})
    results = [form.run(folder, one, {})["signs"] for folder in (root, changed)]
    assert results[0] == results[1]


def test_what_came_with_the_cases_is_named():
    """The other filing does not have to be a case, or a sign of the form."""
    months = [
        str(day.date()) for day in pd.date_range("2010-01-04", periods=30, freq="28D")
    ]
    filings = {"8-K 4.01": months[::10], "8-K 9.01": months, "8-K 7.01": months}
    pages = {t: {"filings": dict(filings)} for t in "ABCD"}
    pages["A"]["filings"]["8-K 5.02"] = months[:1]
    pages["B"]["filings"]["S-8"] = [*months[1:9], months[10]]
    pages["C"]["filings"]["S-8"] = months[:1]
    found = pd.DataFrame(
        [(t, day) for t in "ABCD" for day in months[::10]], columns=["ticker", "filed"]
    )
    # 12 cases. All came with 7.01, two with an S-8 and one with 5.02, which is rare.
    shared = form._same_days(found, ["8-K 4.01"], pages)
    assert shared == {"8-K 7.01": 1.0, "S-8": 0.17}


@pytest.mark.parametrize("wrong", ["S-33", "S-99", "S-98"])
def test_a_sign_without_older_cases_is_refused(root, counted, monkeypatch, wrong):
    """Nobody files S-33, only a fund files S-99, and S-98 is new."""
    pages = form_pages(root)
    pages[-1]["filings"]["S-99"] = ["2010-03-01"]
    pages[0]["filings"]["S-98"] = ["2015-01-01"]
    assert pages[-1]["fund"]
    monkeypatch.setattr(form, "_pages", lambda _: pages)
    monkeypatch.setattr(form, "_Market", None)
    asked = the_form(signs={"fine": ["S-3"], "typo": [wrong]})
    with pytest.raises(ValueError, match="typo has no case from 2004 to 2014"):
        form.run(root, asked, {})


def test_a_fund_is_neither_a_case_nor_a_peer(root, counted):
    market = form._Market(root, form_pages(root), form.SEARCH, 21)
    column = list(market.data["names"]).index(FUND)
    assert np.isnan(market.data["dollars"][:, column]).all()
    filed = pd.DataFrame({"ticker": [FUND], "filed": ["2010-03-01"]})
    assert market.values(filed, 21).empty


def test_no_recent_price_is_read_if_nothing_passed(root, counted, monkeypatch):
    opened = []
    real = form._Market

    def watch(root, pages, part, hold):
        opened.append(part)
        return real(root, pages, part, hold)

    monkeypatch.setattr(form, "_Market", watch)
    report = form.run(root, the_form(signs={"nothing": ["S-3"]}), {})
    assert opened == [form.SEARCH]
    assert report["verdict"] == "fail" and report["opened"] == []


def test_a_given_direction_is_kept(root, counted):
    asked = the_form(signs={"loss": ["8-K 4.01"]}, direction="buy")
    report = form.run(root, asked, {})
    assert report["signs"]["loss"]["direction"] == "buy"
    assert report["verdict"] == "fail"


def test_used_years_give_no_more_than_a_lead(root, counted):
    one = the_form(signs={"loss": ["8-K 4.01"]})
    earlier = {"fingerprint": "other", "opened_kinds": ["8-K 4.01"]}
    report = form.run(root, one, {"before": earlier})
    assert report["verdict"] == "lead" and report["opened_kinds"] == ["8-K 4.01"]
    earlier["opened_kinds"] = ["S-3"]
    report = form.run(root, one, {"before": earlier})
    assert report["verdict"] == "pass" and report["form"] == one.model_dump()


def test_the_same_test_is_refused_under_any_name(tmp_path):
    asked = the_form(name="again", question="Other words?")
    earlier = {"first": {"fingerprint": the_form().fingerprint(), "opened_kinds": []}}
    # The folder is empty, so nothing was read before.
    with pytest.raises(ValueError, match="the same test as first"):
        form.run(tmp_path, asked, earlier)
    form.refuse_repeat(the_form(hold=5), earlier)


WEAK, STRONG = {"verdict": "inconclusive"}, {"verdict": "pass"}


@pytest.mark.parametrize(
    ("older", "recent", "way", "seen", "verdict"),
    [
        (WEAK, None, "avoid", False, "nothing found"),
        ({"verdict": "fail"}, None, "avoid", False, "nothing found"),
        ({"verdict": "too few events"}, None, "avoid", False, "too few events"),
        (STRONG, STRONG, "avoid", False, "pass"),
        (STRONG, WEAK, "avoid", False, "not repeated"),
        (STRONG, {"verdict": "too few events"}, "avoid", False, "not repeated"),
        (STRONG, STRONG, "avoid", True, "lead"),
        (STRONG, STRONG, "buy", False, "lead"),
        (STRONG, WEAK, "buy", True, "not repeated"),
    ],
)
def test_the_verdict_of_a_sign(older, recent, way, seen, verdict):
    line = {"older": older, "recent": recent, "direction": way}
    assert form._verdict(line, seen) == verdict


@pytest.mark.parametrize(
    ("verdicts", "whole"),
    [
        (["nothing found", "pass", "lead"], "pass"),
        (["nothing found", "lead", "not repeated"], "lead"),
        (["nothing found", "not repeated"], "inconclusive"),
        (["nothing found", "too few events"], "fail"),
        (["too few events"], "too few events"),
    ],
)
def test_the_verdict_of_the_form(verdicts, whole):
    assert form._together(verdicts) == whole


# The proof.


@pytest.fixture(scope="module")
def kept(root, counted, tmp_path_factory):
    """The cases that the older study saves, with its own code and its own list."""
    folder = tmp_path_factory.mktemp("older") / "study"
    shutil.copytree(root, folder)
    lines(
        folder / "filings.jsonl",
        [
            notice(page["ticker"], day, "NT 10-K", page["cik"])
            for page in form_pages(root)
            for day in page["filings"].get("NT 10-K", [])
        ],
    )
    (folder / "coverage.json").write_text(json.dumps({"late_companies": {}}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(fair, "DRAWS", 10)
        fair.measure(folder)
    return folder / "events.csv.gz"


def test_the_engine_finds_an_old_result_again(root, kept):
    report = form.prove(root, kept)
    assert set(report) == {"older", "recent"}
    for line in report.values():
        assert line["old"] == line["new"] == line["shared"] > 100
        assert line["near"] == 1.0
        assert line["old_bp"] == pytest.approx(line["new_bp"], abs=0.2)


def test_the_proof_keeps_the_dates_of_the_old_study(root, kept, monkeypatch):
    """The old study read four months of 2015 for its last cases of 2014. Without them
    these cases would be missing, and the proof would compare something else."""
    opened = []
    real = form._Market

    def watch(root, pages, part, *holds):
        opened.append((part, holds))
        return real(root, pages, part, *holds)

    monkeypatch.setattr(form, "_Market", watch)
    form.prove(root, kept)
    assert opened == [(form.OLDER, (63,)), (form.RECENT, (63,))]
    assert (form.OLDER, form.RECENT) == fair.PARTS[::-1]
    assert form.OLDER[-1] == date(2015, 4, 30) and form.SEARCH[-1] == NEW_YEAR
    old = pd.read_csv(kept)
    old = old[(old["part"] == form.OLDER[0]) & old["beyond_similar"].notna()]
    assert old["session"].max() > str(DAYS[row_of(NEW_YEAR) - 63])


def test_companies_that_left_or_changed_their_ticker_do_no_harm(root, kept, tmp_path):
    table = pd.read_csv(kept)
    moved = table["cik"] % 9 == 0
    table.loc[moved, "ticker"] = "OLD" + table.loc[moved, "ticker"].astype(str)
    gone = table[table["cik"] % 10 == 1].assign(cik=lambda t: t["cik"] + 5000)
    path = tmp_path / "events.csv"
    pd.concat([table, gone]).to_csv(path, index=False)
    line = form.prove(root, path)["recent"]
    assert line["old"] > line["new"] == line["shared"] and line["near"] == 1.0


@pytest.mark.parametrize(
    "spoil",
    [
        lambda t: t.assign(beyond_similar=t["beyond_similar"] + 0.006),
        lambda t: t.assign(
            beyond_similar=t["beyond_similar"]
            + np.tile([0.03, -0.03], len(t))[: len(t)]
        ),
        lambda t: t[t.index % 4 > 0],
        lambda t: t.assign(session=t["session"].where(t.index % 4 > 0, "2016-01-04")),
    ],
    ids=["other average", "other returns", "cases missing", "cases elsewhere"],
)
def test_a_difference_from_the_old_result_stops_everything(root, kept, spoil, tmp_path):
    table = pd.read_csv(kept)
    path = tmp_path / "events.csv"
    spoil(table).to_csv(path, index=False)
    with pytest.raises(ValueError, match="does not find the old result again"):
        form.prove(root, path)


def test_the_proof_looks_at_the_days_of_the_old_study_only(root, kept, tmp_path):
    """The old study ended earlier. What came later is no difference."""
    table = pd.read_csv(kept)
    path = tmp_path / "events.csv"
    table[table["session"] < "2018"].to_csv(path, index=False)
    line = form.prove(root, path)["recent"]
    assert line["old"] == line["new"] == line["shared"] < 400


def test_too_many_pages_without_an_answer_stop_everything(root, tmp_path):
    for name in ("companies.jsonl", "priced.json"):
        shutil.copy(root / name, tmp_path / name)
    shutil.copytree(root / "prices", tmp_path / "prices")
    rows = form_pages(root)
    for row in rows[:30]:
        row["note"] = "does not load"
    lines(tmp_path / "industries.jsonl", rows)
    with pytest.raises(ValueError, match="30 of 93 companies have no usable page"):
        form.run(tmp_path, the_form(), {})


def test_the_traded_dollars_are_those_of_the_common_test(root):
    """The catalogue groups a case as the test would, by what was known before."""
    frame = pd.read_csv(root / "prices" / "S001.csv", index_col=0, parse_dates=True)
    frame.loc[frame.index[500], "Volume"] = 0
    usual = form._usual_dollars(frame.reindex(INDEX))
    panels = crowd.panels({"S001": frame.copy(), "SPY": prices(1)}, INDEX)
    data = panels["dollars"][:, list(panels["names"]).index("S001")]
    same = np.isfinite(data)
    assert (np.isfinite(usual) == same).all() and 0 < same.sum() < len(same)
    assert usual[same] == pytest.approx(data[same])


def test_the_years_of_earlier_studies_are_marked_as_used():
    assert form.USED == {"NT 10-K", "NT 10-Q", "8-K 2.02", "SC TO-I", "10-K", "10-Q"}


def test_pages_have_to_be_complete(root, tmp_path, monkeypatch):
    for name in ("companies.jsonl", "priced.json"):
        (tmp_path / name).write_text((root / name).read_text())
    (tmp_path / "prices").mkdir()
    (tmp_path / "prices" / "S000.csv").write_text("")
    with pytest.raises(ValueError, match="1 are left"):
        form._pages(tmp_path)
