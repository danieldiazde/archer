"""Similar companies: made-up reports, a made-up SEC and made-up prices."""

import gzip
import json
import lzma
import shutil
import sys
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from test_changes import VOCABULARY, client, serve, stamp
from test_events import Reply
from test_fair import LARGE
from test_unseen import Missing

from archer.data.daily import completed_sessions
from archer.events import __main__ as cli
from archer.events import bench, changes, earnings, foreign, similar
from archer.events import edgar as sec

NOW = datetime(2018, 7, 20, 22, tzinfo=UTC)
DAYS = completed_sessions(similar.PRICES_FROM, NOW)[:-5]
INDEX = pd.DatetimeIndex(DAYS)


@pytest.fixture(autouse=True)
def cheap(monkeypatch):
    monkeypatch.setattr(similar, "DRAWS", 300)
    monkeypatch.setattr(similar, "FEWEST_A_MONTH", 50)
    # The invented prices end in 2018, so the invented years are unseen earlier.
    monkeypatch.setattr(similar, "UNSEEN_FROM", date(2016, 1, 1))
    monkeypatch.setattr(similar, "HALFWAY", date(2017, 3, 1))
    monkeypatch.setattr(similar, "FEWEST_COMPANIES", 2)
    monkeypatch.setattr(bench, "STOCKS_LEAST", 40)
    monkeypatch.setattr(bench, "PER_NUMBER", 5)


# Reading.

ABOUT = VOCABULARY[:300]
OTHER = VOCABULARY[300:1000]


def page(*parts):
    return "<html><body>" + "".join(f"<p>{part}</p>" for part in parts) + "</body>"


def text(words):
    return " ".join(words)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Item 1. Business", "Item 1A. Risk Factors"),
        ("ITEM&nbsp;1.</p><p>BUSINESS", "ITEM&#160;1A.</p><p>RISK FACTORS"),
        ("Item 1 - Business", "Item 1B. Unresolved Staff Comments"),
        ("&#8203; Item 1: Description of Business", "Item 2. Properties"),
        ("Items 1 and 2. Business and Properties", "Item 1A. Risk Factors"),
        ("Items 1 and 2. Business and Properties", "Item 3. Legal Proceedings"),
        ("Item 1. Business", "Item 1C. Cybersecurity"),
        ("PART I - ITEM 1. BUSINESS", "PART I, ITEM 1A. RISK FACTORS"),
        ("Item I. Business", "Risk Factors"),
        ("Item 1. Business", "Item 1. A. Risk Factors"),
        ("Item 1. Business", "Item 1 (a) Risk Factors"),
    ],
)
def test_the_business_part_lies_between_two_headings(before, after):
    contents = page("Item 1. Business 3", "Item 1A. Risk Factors 9", "Item 2. 20")
    whole = contents + page(before, text(ABOUT), after, text(OTHER))
    found = similar.description(whole)
    assert set(ABOUT) <= found and not found & set(OTHER)


def test_other_items_do_not_open_the_business_part():
    for heading in ("Item 1A. Risk", "Item 10. Directors", "Item 1 B.", "Our item 1"):
        whole = page(heading, text(OTHER), "Item 2. Properties")
        assert similar.description(whole) == set()


def test_a_later_mention_of_the_item_does_not_replace_the_part():
    later = "Item 1, Business Segments, provides more. " + text(OTHER)
    whole = page("Item 1. Business", text(ABOUT), "Item 1A. Risk Factors")
    found = similar.description(whole + page(later, "Item 3. Legal Proceedings"))
    assert set(ABOUT) <= found and not found & set(OTHER)


def test_a_mention_within_a_sentence_does_not_end_the_part():
    whole = page("Item 1. Business", text(ABOUT[:150]) + " see Item 1A of this report")
    whole += page("Risk factors that matter to us are many.")
    whole += page(text(ABOUT[150:]), "Item 1A. Risk Factors")
    assert set(ABOUT) <= similar.description(whole)


def test_a_short_part_and_hidden_words_describe_nothing():
    for count, described in ((197, False), (198, True)):
        # The heading adds "item" and "business".
        whole = page("Item 1. Business", text(ABOUT[:count]), "Item 1A. Risk")
        assert bool(similar.description(whole)) == described
    hidden = f'<div style="display:none">{text(ABOUT)}</div>'
    assert not similar.description(page("Item 1. Business", hidden, "Item 2."))


def test_a_prospectus_has_headings_without_numbers():
    contents = page("Business", "Management", "Underwriting")
    risk = page("Risk Factors", "Our business may suffer.", text(OTHER))
    parts = ("BUSINESS", text(ABOUT[:150]), "Management believes in rockets.")
    whole = contents + risk + page(*parts, text(ABOUT[150:]), "MANAGEMENT", text(OTHER))
    found = similar.newcomer(whole)
    assert set(ABOUT) <= found and not found & set(OTHER)


def report(accession, accepted, period="2014-12-31", form="10-K"):
    return {
        "accession": accession,
        "form": form,
        "accepted": accepted,
        "period": period,
        "url": f"{sec.ARCHIVES}/data/1/{accession}/a.htm",
    }


def test_a_report_is_read_if_it_counts_when_a_map_is_drawn():
    index = pd.DatetimeIndex(DAYS)
    ends = similar.quarter_ends(index)
    assert str(DAYS[ends[0]]) == "2012-12-31" and str(DAYS[ends[-1]]) == "2018-06-29"
    assert {DAYS[at].month for at in ends} == {3, 6, 9, 12} and len(ends) == 23
    closes = [similar.market_hours(DAYS[at])[1] for at in ends]
    reports = [
        report("old", "2011-12-31T12:00:00.000Z", "2011-09-30"),
        report("a", "2013-02-20T12:00:00.000Z", "2012-12-31"),
        # Another report of the same period does not replace the first one.
        report("twice", "2013-05-20T12:00:00.000Z", "2012-12-31"),
        # Out after the close of March 31, 2014, and so not yet on that map.
        report("b", "2014-03-31T20:30:00.000Z", "2013-12-31"),
        report("late", "2016-02-20T12:00:00.000Z", "2015-12-31"),
    ]

    def names(traded):
        return [r["accession"] for r in similar.wanted(reports, closes, traded)]

    always = np.ones(len(ends), dtype=bool)
    assert names(always) == ["a", "b", "late"]
    assert names(~always) == []
    one = always.copy()
    one[:] = False
    # On March 31, 2014 the newest public report is still the one of 2013.
    one[5] = True
    assert str(DAYS[ends[5]]) == "2014-03-31" and names(one) == ["a"]
    # 460 days after March 31, 2014 is July 4, 2015. In September it is too old.
    one[:] = False
    one[[10, 11]] = True
    assert [str(DAYS[ends[i]]) for i in (10, 11)] == ["2015-06-30", "2015-09-30"]
    assert names(one) == ["b"]
    one[10] = False
    assert names(one) == []


class Listed:
    def __init__(self, rows):
        self.rows = rows

    def listings(self):
        fields = ("cik", "ticker", "name", "exchange")
        return [dict(zip(fields, row, strict=True)) for row in self.rows]


def test_the_list_of_companies_is_saved_once(tmp_path):
    rows = [
        (1, "A", "A Corp", "NYSE"),
        (2, "B", "B Corp", "Nasdaq"),
        (3, "C", "C Corp", "OTC"),
        (4, "A", "Another A", "NYSE"),
    ]
    root = tmp_path / "study"
    assert similar.collect(Listed(rows), root) == {"companies": 2, "only": None}
    kept = (root / "companies.jsonl").read_text()
    assert "A Corp" in kept and "Another" not in kept and "C Corp" not in kept
    assert similar.collect(Listed(rows[:1]), root)["companies"] == 2
    assert (root / "companies.jsonl").read_text() == kept
    with pytest.raises(ValueError, match="other limits"):
        similar.collect(Listed(rows), root, only=["A"])
    with pytest.raises(ValueError, match="lists only 1 companies"):
        similar.collect(Listed(rows[:1]), tmp_path / "few")
    assert not (tmp_path / "few" / "companies.jsonl").exists()
    with pytest.raises(ValueError, match=r"Not on the SEC's list: \['C'\]"):
        similar.collect(Listed(rows), tmp_path / "check", only=["A", "C"])
    found = similar.collect(Listed(rows), tmp_path / "one", only=["B", "B"])
    assert found == {"companies": 1, "only": ["B"]}


# The map.


def coded(*texts):
    numbers = {}
    return [similar.numbered(words.split(), numbers) for words in texts]


def test_likeness_by_hand(monkeypatch):
    monkeypatch.setattr(similar, "COMMON", 0.5)
    # "the" is in more than half of the four texts, and "x" to "z" are in one only.
    texts = coded(
        "the rocket launch orbit x",
        "the rocket launch orbit satellite",
        "the bank loan satellite y",
        "bank loan z z",
    )
    alike = similar.likeness(texts)
    assert alike[0, 1] == pytest.approx(3 / np.sqrt(3 * 4))
    assert alike[1, 2] == pytest.approx(1 / np.sqrt(4 * 3))
    assert alike[2, 3] == pytest.approx(2 / np.sqrt(3 * 2))
    assert alike[0, 2] == alike[0, 3] == 0
    assert np.allclose(alike, alike.T)


def test_a_text_without_shared_words_is_like_nobody(monkeypatch):
    monkeypatch.setattr(similar, "COMMON", 1.0)
    alike = similar.likeness(coded("a b", "a b", "q"))
    assert alike[2].tolist() == [0, 0, 0] and alike[0, 1] == pytest.approx(1)


@pytest.mark.parametrize(("sharing", "counts"), [(2, True), (3, False)])
def test_a_quarter_of_the_companies_may_share_a_word(sharing, counts):
    texts = [f"own{i} rare" if i < sharing else f"own{i}" for i in range(8)]
    alike = similar.likeness(coded(*texts))
    assert alike[0, 1] == pytest.approx(1.0 if counts else 0.0)


def test_every_company_gets_the_same_number_of_links():
    rng = np.random.default_rng(2)
    sizes = rng.integers(300, 900, 450)
    texts = [np.sort(rng.choice(9000, size, replace=False)) for size in sizes]
    names = [str(i) for i in range(450)]
    linked = similar.links(texts, names)
    # One percent of the 449 others, rounded up.
    assert linked.sum(axis=1).min() == 5 and linked.sum() < 5 * 450 + 50
    assert not linked.diagonal().any()
    alike = similar.likeness(texts)
    np.fill_diagonal(alike, np.nan)
    beyond = alike[7] - np.nanmedian(alike, axis=0)
    beyond[7] = -9
    assert set(np.flatnonzero(linked[7])) >= set(np.argsort(-beyond)[:5])
    # A small map still needs three.
    assert similar.links(texts[:60], names[:60]).sum(axis=1).min() == 3


def test_a_long_text_that_is_a_little_like_everyone_is_on_no_list(monkeypatch):
    monkeypatch.setattr(similar, "COMMON", 1.0)
    monkeypatch.setattr(similar, "LEAST_LINKED", 1)
    # Five pairs of short texts with a little in common, and one text with it all.
    words = [[f"{kind}{i}" for i in range(20)] for kind in "abcde"]
    texts = [" ".join(w[i : i + 12]) for w in words for i in (0, 8)]
    everything = coded(*texts, " ".join(word for w in words for word in w))
    alike = similar.likeness(everything)
    # By likeness alone, it would be the first choice of every other company.
    assert alike[0, -1] > alike[0, 1]
    linked = similar.links(everything, [str(i) for i in range(11)])
    assert [np.flatnonzero(linked[i]).tolist() for i in range(4)] == [
        [1],
        [0],
        [3],
        [2],
    ]


def test_the_usual_likeness_is_the_median_of_the_other_company():
    alike = np.array([[np.nan, 0.5, 0.9], [0.2, np.nan, 0.3], [0.8, 0.1, np.nan]])
    # The columns have medians of 0.5, 0.3 and 0.6.
    beyond = similar._beyond(alike)
    assert beyond[0, 1:] == pytest.approx([0.2, 0.3])
    assert beyond[2, :2] == pytest.approx([0.3, -0.2])
    four = np.array([[0.1, 0.2, 0.3, 0.9]]).T
    assert similar._beyond(four)[3, 0] == pytest.approx(0.65)


def test_companies_with_one_common_report_are_never_linked(monkeypatch):
    monkeypatch.setattr(similar, "COMMON", 1.0)
    monkeypatch.setattr(similar, "LEAST_LINKED", 1)
    texts = coded("a b c", "a b c", "a b d", "x y")
    linked = similar.links(texts, ["r1", "r1", "r2", "r3"])
    assert linked[0].tolist() == [False, False, True, False]
    # Nothing in common is no link, however short the list is.
    assert not linked[3].any()
    assert similar.links(texts[:1], ["r1"]).tolist() == [[False]]
    assert not similar.links(texts[:2], ["r1", "r1"]).any()


def filer(name, *reports, sector="tech"):
    rows = [
        {"accession": key, "words": words, "why": None} for _, key, words in reports
    ]
    times = [
        datetime.fromisoformat(day if "T" in day else f"{day}T12:00:00+00:00")
        for day, *_ in reports
    ]
    return {"ticker": name, "sector": sector, "reports": rows, "times": times}


def market(names):
    """What every stock earned, 1% for the first, 2% for the second and so on."""
    earned = np.tile(np.arange(1, len(names) + 1) / 100, (len(DAYS), 1))
    group = np.zeros((len(DAYS), len(names)), dtype=int)
    return earned, group, {name: i for i, name in enumerate(names)}


SPACE = np.arange(100)
MONEY = np.arange(200, 300)
NAMES = list("ABCDEFGH")


@pytest.fixture
def two_kinds(monkeypatch):
    """A to D fly, and E to H lend."""
    monkeypatch.setattr(similar, "COMMON", 0.7)
    monkeypatch.setattr(similar, "LINKED", 3 / 7)
    return [
        filer(name, ("2013-02-20", f"r{name}", SPACE if name < "E" else MONEY))
        for name in NAMES
    ]


def scores(found, day, column="score"):
    rows = found[INDEX[found["at"].to_numpy()] == pd.Timestamp(day)]
    return dict(zip(rows["ticker"], rows[column].round(6), strict=True))


def test_the_signal_is_the_average_move_of_the_linked_companies(two_kinds):
    found = similar.signals(two_kinds, *market(NAMES), INDEX)
    got = scores(found, "2013-03-28")
    # B, C and D earned 2%, 3% and 4%. The company itself does not count.
    assert got["A"] == 0.03 and got["D"] == 0.02
    assert got["E"] == 0.07 and got["H"] == 0.06
    assert set(found["linked"]) == {3}
    # The first map with these reports is the one of March 2013.
    days = INDEX[np.unique(found["at"])]
    assert str(days[0].date()) == "2013-03-28"
    # 460 days later the reports are too old, and the last map is that of March 2014.
    assert str(days[-1].date()) == "2014-05-30"
    assert len(days) == 15


def test_linked_companies_that_hardly_trade_or_have_no_price_do_not_count(two_kinds):
    earned, group, column = market(NAMES)
    march = DAYS.index(date(2013, 3, 28))
    april = DAYS.index(date(2013, 4, 30))
    earned[march, column["B"]] = np.nan
    group[april, column["F"]] = -1
    found = similar.signals(two_kinds, earned, group, column, INDEX)
    # A, C and D have only two others left in March. B itself still has three.
    assert set(scores(found, "2013-03-28")) == {"B", "E", "F", "G", "H"}
    assert set(scores(found, "2013-04-30")) == {"A", "B", "C", "D", "F"}


def test_a_company_that_trades_too_little_at_the_quarter_is_not_on_the_map(two_kinds):
    earned, group, column = market(NAMES)
    group[DAYS.index(date(2013, 3, 28)), column["D"]] = -1
    found = similar.signals(two_kinds, earned, group, column, INDEX)
    assert "A" not in scores(found, "2013-04-30") and "E" in scores(found, "2013-04-30")
    # The next map has it again.
    assert "A" in scores(found, "2013-06-28")


def test_the_newest_public_report_decides_and_a_map_holds_for_a_quarter(two_kinds):
    # A starts to lend. Its new report is out one second after the close of June 28.
    second = "2013-06-28T20:00:01+00:00"
    new = filer("A", ("2013-02-20", "rA", SPACE), (second, "rA2", MONEY))
    found = similar.signals([new, *two_kinds[1:]], *market(NAMES), INDEX)
    for day, score in (
        ("2013-06-28", 0.03),
        ("2013-08-30", 0.03),
        ("2013-09-30", 0.065),
    ):
        assert scores(found, day)["A"] == score
    on_time = filer(
        "A",
        ("2013-02-20", "rA", SPACE),
        ("2013-06-28T20:00:00+00:00", "rA2", MONEY),
    )
    found = similar.signals([on_time, *two_kinds[1:]], *market(NAMES), INDEX)
    assert scores(found, "2013-06-28")["A"] == 0.065
    # A newer report without a description takes the company off the map.
    empty = np.array([], dtype=int)
    gone = filer("A", ("2013-02-20", "rA", SPACE), ("2013-05-01", "rA2", empty))
    found = similar.signals([gone, *two_kinds[1:]], *market(NAMES), INDEX)
    assert "A" in scores(found, "2013-05-31")
    assert "A" not in scores(found, "2013-06-28")


def test_companies_that_report_together_do_not_move_each_other(two_kinds):
    two_kinds[1]["reports"][0]["accession"] = "rA"
    found = scores(similar.signals(two_kinds, *market(NAMES), INDEX), "2013-03-28")
    # A and B have only C and D left. C and D still have three.
    assert set(found) == {"C", "D", "E", "F", "G", "H"}


def test_a_list_has_a_direction(two_kinds, monkeypatch):
    # A lists F, G and H, and everyone else lists A, B and C.
    lists = np.zeros((8, 8), dtype=bool)
    lists[0, 5:] = lists[1:, :3] = True
    np.fill_diagonal(lists, False)
    monkeypatch.setattr(similar, "links", lambda texts, reports: lists)
    for company in two_kinds[1:]:
        company["sector"] = "other"
    found = similar.signals(two_kinds, *market(NAMES), INDEX)
    assert scores(found, "2013-03-28") == {
        "A": 0.07, "D": 0.02, "E": 0.02, "F": 0.02, "G": 0.02, "H": 0.02
    }  # fmt: skip
    elsewhere = scores(found, "2013-03-28", "elsewhere")
    # Only A has three links to another industry. The others have A alone.
    assert elsewhere.pop("A") == 0.07 and np.isnan(list(elsewhere.values())).all()
    mapped = [(c, c["reports"][0]) for c in two_kinds]
    for i, (_, newest) in enumerate(mapped):
        newest["words"] = np.arange(100 * (i + 1))
    assert similar._shape(mapped) == {
        "companies": 8,
        # Eighteen of 22 links: all but the three of A and those of the others to A.
        "links_within_an_industry": round((lists.sum() - 3 - 7) / lists.sum(), 3),
        "most_often_linked": 7,
        "words": [135, 450, 765],
    }


def test_links_to_other_industries_are_counted_apart(two_kinds):
    for company, name in zip(two_kinds, ("x", "y", "y", "y"), strict=False):
        company["sector"] = name
    found = similar.signals(two_kinds, *market(NAMES), INDEX)
    other = scores(found, "2013-03-28", "elsewhere")
    # A is the only one with three linked companies from elsewhere.
    assert other["A"] == 0.03
    assert np.isnan([other[name] for name in "BCDEFGH"]).all()


def test_nothing_after_the_month_end_changes_a_signal(two_kinds):
    earned, group, column = market(NAMES)
    before = similar.signals(two_kinds, earned, group, column, INDEX)
    cut = DAYS.index(date(2013, 8, 30)) + 1
    earned[cut:], group[cut:] = 9.0, -1
    changed = [
        filer(c["ticker"], ("2013-02-20", f"r{c['ticker']}", c["reports"][0]["words"]))
        for c in two_kinds
    ]
    changed[0] = filer("A", ("2013-02-20", "rA", SPACE), ("2013-09-03", "n", MONEY))
    after = similar.signals(changed, earned, group, column, INDEX)
    old = before[before["at"] < cut].reset_index(drop=True)
    pd.testing.assert_frame_equal(old, after[after["at"] < cut].reset_index(drop=True))


# Judging a whole invented market.

KINDS, EACH = 12, 10
STOCKS = [f"S{i:03d}" for i in range(KINDS * EACH)]


def moved(steps):
    factor = np.exp(steps.cumsum())
    close = 100 * factor
    opened = 100 * np.concatenate([[1.0], factor[:-1]])
    return pd.DataFrame(
        {
            "Open": opened,
            "High": np.maximum(opened, close),
            "Low": np.minimum(opened, close),
            "Close": close,
            "Adj Close": close,
            "Volume": LARGE / close,
        },
        index=INDEX,
    )


def invent(root, slow, until=None):
    """A move of a kind of company reaches its members at once by a fifth, and by
    `slow` over the next 21 sessions, up to the day `until`."""
    rng = np.random.default_rng(7)
    kinds = rng.normal(0, 0.012, (len(DAYS), KINDS))
    late = np.zeros_like(kinds)
    for back in range(1, 22):
        late[back:] += kinds[:-back] / 21
    if until is not None:
        late[INDEX >= pd.Timestamp(until)] = 0
    steps = rng.normal(0, 0.008, (len(DAYS), len(STOCKS)))
    steps += np.repeat(0.6 * kinds + slow * late, EACH, axis=1)
    (root / "prices").mkdir(parents=True)
    (root / "reports").mkdir()
    moved(np.zeros(len(DAYS))).to_csv(root / "prices" / "SPY.csv")
    companies = []
    for i, name in enumerate(STOCKS):
        moved(steps[:, i]).to_csv(root / "prices" / f"{name}.csv")
        kind = i // EACH
        words = VOCABULARY[kind * 120 : kind * 120 + 120]
        own = {"cik": i + 1, "ticker": name, "name": f"{name} Corp"}
        companies.append(own)
        reports = [
            {
                "accession": f"{name}-{year}",
                "published": f"{year}-02-{1 + i % 27:02d}T21:00:00+00:00",
                "words": text(sorted([*words, f"own{i}"])),
                "why": None,
            }
            for year in range(2012, 2019)
        ]
        # Two industries in every kind, so that links reach across.
        about = {"note": None, "sic": "3571" if i % 2 else "2834", "reports": reports}
        (root / "reports" / f"{i + 1}.json").write_text(json.dumps(own | about))
    lines = "".join(json.dumps(row) + "\n" for row in companies)
    (root / "companies.jsonl").write_text(lines)
    (root / "through.txt").write_text(str(DAYS[-1]))
    (root / "coverage.json").write_text('{"only": null}')
    (root / "priced.json").write_text('{"missing": []}')
    return root


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """Stocks follow slowly, or at once, or only until the unseen years begin."""
    return {
        name: invent(tmp_path_factory.mktemp(name) / "study", *how)
        for name, how in {
            "slow": (0.35,),
            "quick": (0.0,),
            "over": (0.35, "2016-01-01"),
        }.items()
    }


@pytest.fixture(autouse=True)
def few_links(monkeypatch, request):
    if "worlds" in request.fixturenames:
        # All others of the same kind.
        monkeypatch.setattr(similar, "LINKED", (EACH - 1) / (len(STOCKS) - 1))


def test_a_market_where_similar_stocks_follow_is_told_from_the_others(worlds):
    slow = similar.measure(worlds["slow"])
    assert slow["opened"] and slow["knows_something"]
    assert slow["knows"]["main_bp"] > 60
    assert slow["companies"] == len(STOCKS) and slow["median_linked"] == EACH - 1
    known, knows = slow["known_years"], slow["knows"]
    # The first reports are public at the map of December 2012. The known years end
    # so early that no return of theirs reaches into 2016.
    assert (known["first_month"], known["last_month"]) == ("2013-01-31", "2015-09-30")
    assert INDEX[list(DAYS).index(date(2015, 9, 30)) + 63].year == 2015
    assert (knows["first_month"], knows["last_month"]) == ("2016-01-29", "2018-03-29")
    assert known["events"] == 33 * len(STOCKS) and knows["events"] == 27 * len(STOCKS)
    assert slow["pays"]["events"] == knows["events"]
    halves = [slow[k]["events"] for k in ("before_halfway", "from_halfway")]
    assert halves == [14 * len(STOCKS), 13 * len(STOCKS)]
    assert slow["tries"] == bench.ATTEMPTS
    assert slow["last_map"] == {
        "companies": len(STOCKS),
        "links_within_an_industry": 0.444,
        "most_often_linked": EACH - 1,
        "words": [121, 121, 121],
        "day": "2018-06-29",
    }
    # Large stocks cost 0.10% a side, and only the second question pays them.
    free, paid = (
        slow["others"][f"{x}_sessions"]["main_bp"]
        for x in ("knows_in_63", "pays_in_21")
    )
    assert free - slow["pays"]["main_bp"] == pytest.approx(20, abs=0.11)
    assert knows["main_bp"] - paid == pytest.approx(20, abs=0.11)
    assert similar.measure(worlds["slow"]) == slow


def test_the_later_years_stay_closed_if_the_known_ones_show_nothing(worlds):
    report = similar.measure(worlds["quick"])
    assert not report["opened"] and not report["knows_something"]
    assert report["verdict"] in ("fail", "inconclusive")
    assert not report.keys() & {"knows", "pays", "before_halfway", "others"}
    rows = pd.read_csv(worlds["quick"] / "signals.csv.gz")
    assert rows["month_end"].max() == "2015-09-30"
    similar.measure(worlds["slow"])
    slow = pd.read_csv(worlds["slow"] / "signals.csv.gz")
    assert slow["month_end"].max() == "2018-03-29"
    assert not slow["month_end"].between("2015-10-01", "2015-12-31").any()


def test_closed_years_are_not_even_counted(worlds, tmp_path):
    root = copied(worlds["quick"], tmp_path)
    # Ten companies report for the first time after the known years.
    for number in range(1, 11):
        keep_reports(root, number, slice(4, None))
    report = similar.measure(root)
    assert not report["opened"] and report["companies"] == len(STOCKS) - 10


def keep_reports(root, number, part):
    path = root / "reports" / f"{number}.json"
    row = json.loads(path.read_text())
    row["reports"] = row["reports"][part]
    path.write_text(json.dumps(row))


def test_an_effect_that_ended_knows_nothing_today(worlds):
    report = similar.measure(worlds["over"])
    assert report["opened"] and report["known_years"]["verdict"] == "pass"
    assert not report["knows_something"] and report["verdict"] != "pass"


def test_a_second_calculation_agrees(worlds):
    report = similar.measure(worlds["slow"])
    rows = pd.read_csv(worlds["slow"] / "signals.csv.gz", parse_dates=["month_end"])
    # The signal again, from the prices and the kinds alone.
    closes = pd.DataFrame(
        {
            name: pd.read_csv(worlds["slow"] / "prices" / f"{name}.csv")["Close"]
            for name in STOCKS
        }
    )
    earned = (closes / closes.shift(21) - 1).set_index(INDEX)
    day = pd.Timestamp("2014-10-31")
    kind = earned.loc[day, STOCKS[:EACH]]
    month = rows[rows["month_end"] == day].set_index("ticker")["score"]
    for name in STOCKS[:EACH]:
        assert month[name] == pytest.approx(kind.drop(name).mean(), rel=1e-4)
    gaps = []
    for _, month in rows[rows["month_end"] >= "2016-01-01"].groupby("month_end"):
        order = month["score"].argsort().to_numpy()
        values, fifth = month["return_21"].to_numpy(), len(month) // 5
        gaps.append(values[order[-fifth:]].mean() - values[order[:fifth]].mean())
    assert report["knows"]["main_bp"] == pytest.approx(1e4 * np.mean(gaps), rel=0.02)


def judged(verdict="pass", main_bp=50.0):
    return {"verdict": verdict, "main_bp": main_bp}


def copied(root, target):
    new = target / "study"
    shutil.copytree(root, new)
    for name in ("result.json", "signals.csv.gz", "map.json.gz"):
        (new / name).unlink(missing_ok=True)
    return new


def test_every_question_is_asked_as_registered(worlds, tmp_path, monkeypatch):
    asked = []

    def judge(signals, data, index, plan, *, draws):
        days = index[signals["at"].to_numpy()]
        score = round(float(signals["score"].abs().sum()), 6)
        asked.append((plan, f"{days.min():%Y-%m}", f"{days.max():%Y-%m}", data, score))
        return judged() | {"events": len(signals)}

    monkeypatch.setattr(bench, "judge", judge)
    report = similar.measure(copied(worlds["slow"], tmp_path))

    def plan(horizon, charged):
        return bench.Plan("ranking", horizon=horizon, cell="M", charged=charged)

    side = [
        plan(5, False),
        plan(63, False),
        plan(21, True),
        plan(21, False),
        plan(63, True),
        plan(21, False),
    ]
    ours = [plan(21, False), *[plan(63, True)] * 3]
    assert [a[0] for a in asked] == [plan(21, False), *side, *ours, *side]
    known, unseen = ("2013-01", "2015-09"), ("2016-01", "2018-03")
    halves = [("2016-01", "2017-02"), ("2017-03", "2018-03")]
    assert [a[1:3] for a in asked] == [
        *[known] * 7,
        unseen,
        unseen,
        *halves,
        *[unseen] * 6,
    ]
    beyond = asked[0][3]["return_21"]
    plain = [i for i, a in enumerate(asked) if a[3]["return_21"] is not beyond]
    assert plain == [4, 5, 14, 15]
    # Only the last question of each step uses other scores.
    assert {asked[i][4] for i in range(6)} == {asked[0][4]} != {asked[6][4]}
    assert {asked[i][4] for i in (7, 8, *range(11, 16))} == {asked[7][4]}
    assert asked[16][4] != asked[7][4]
    assert report["verdict"] == "pass" and report["opened"]


@pytest.mark.parametrize("half", [9, 10])
def test_both_halves_have_to_pay(worlds, tmp_path, monkeypatch, half):
    calls = []

    def judge(*a, **k):
        calls.append(1)
        return judged(main_bp=-1.0 if len(calls) == half + 1 else 50.0)

    monkeypatch.setattr(bench, "judge", judge)
    report = similar.measure(copied(worlds["slow"], tmp_path))
    assert report["verdict"] == "inconclusive" and report["knows_something"]


def test_similar_stocks_come_from_the_same_industry_without_funds(
    worlds, tmp_path, monkeypatch
):
    seen = []
    real = similar.fair.compared

    def compared(frames, index, funds, sectors):
        seen.append((funds, sectors))
        return real(frames, index, funds, sectors)

    monkeypatch.setattr(similar.fair, "compared", compared)
    root = copied(worlds["quick"], tmp_path)
    change(root, 2, note="blank check", reports=[])
    change(root, 1, note="fund")
    similar.measure(root)
    funds, sectors = seen[0]
    assert funds == set(STOCKS[:2]) and sectors.keys() == set(STOCKS[2:])
    assert len(set(sectors.values())) == 2


@pytest.mark.parametrize(
    ("known", "said"), [("fail", "fail"), ("inconclusive", "inconclusive")]
)
def test_a_closed_gate_decides(worlds, tmp_path, monkeypatch, known, said):
    monkeypatch.setattr(bench, "judge", lambda *a, **k: judged(known))
    report = similar.measure(copied(worlds["slow"], tmp_path))
    assert (report["verdict"], report["opened"]) == (said, False)


def change(root, count, **new):
    """Give the first companies, or all their reports, another note."""
    for number in range(1, count + 1):
        path = root / "reports" / f"{number}.json"
        row = json.loads(path.read_text())
        if "note" in new:
            row |= new
        else:
            row["reports"] = [r | new for r in row["reports"]]
        path.write_text(json.dumps(row))


@pytest.mark.parametrize(
    ("count", "new", "said"),
    [
        (3, {"note": "does not load", "reports": []}, "3 of 120 companies"),
        (3, {"why": "not found", "words": ""}, "21 of 840 reports do not load"),
        (19, {"why": "no description", "words": ""}, "133 of 840 reports describe"),
    ],
)
def test_too_many_gaps_stop_the_study(worlds, tmp_path, count, new, said):
    root = copied(worlds["slow"], tmp_path)
    change(root, count, **new)
    with pytest.raises(ValueError, match=said):
        similar.measure(root)
    assert not (root / "result.json").exists()


def test_an_unfinished_reading_and_lost_prices_stop_the_study(worlds, tmp_path):
    root = copied(worlds["slow"], tmp_path)
    (root / "priced.json").write_text(json.dumps({"missing": STOCKS[:19]}))
    with pytest.raises(ValueError, match="19 of 120 companies have no prices"):
        similar.measure(root)
    (root / "reports" / "7.json").unlink()
    with pytest.raises(ValueError, match="similar-read to its end"):
        similar.measure(root)


def test_too_few_signals_stop_the_study(worlds, tmp_path, monkeypatch):
    monkeypatch.setattr(similar, "FEWEST_A_MONTH", 121)
    with pytest.raises(ValueError, match="Only 3,960 signals in 33 months"):
        similar.measure(copied(worlds["slow"], tmp_path))


def test_too_few_later_signals_stop_it_too(worlds, tmp_path, monkeypatch):
    root = copied(worlds["slow"], tmp_path)
    for number in range(1, 61):
        keep_reports(root, number, slice(0, 4))
    monkeypatch.setattr(similar, "FEWEST_A_MONTH", 90)
    with pytest.raises(ValueError, match="signals in 27 months"):
        similar.measure(root)


def test_a_fund_is_neither_a_signal_nor_a_link(worlds, tmp_path):
    root = copied(worlds["slow"], tmp_path)
    change(root, 1, note="fund", reports=[])
    report = similar.measure(root)
    assert report["companies"] == len(STOCKS) - 1
    rows = pd.read_csv(root / "signals.csv.gz")
    assert STOCKS[0] not in set(rows["ticker"])
    assert set(rows.loc[rows["ticker"] == STOCKS[1], "linked"]) == {EACH - 2}


def test_a_result_belongs_to_its_inputs(worlds, tmp_path):
    root = tmp_path / "study"
    similar.measure(worlds["slow"])
    shutil.copytree(worlds["slow"], root)
    change(root, 1, note="fund")
    with pytest.raises(ValueError, match="inputs changed"):
        similar.measure(root)
    shutil.copy(worlds["slow"] / "reports" / "1.json", root / "reports")
    assert similar.measure(root)["opened"]
    with (root / "prices" / "S005.csv").open("a") as out:
        out.write("\n")
    with pytest.raises(ValueError, match="inputs changed"):
        similar.measure(root)


def test_a_new_company_is_put_on_the_last_map(worlds):
    similar.measure(worlds["slow"])
    path = worlds["slow"] / "map.json.gz"
    saved = json.loads(gzip.decompress(path.read_bytes()))
    assert saved["day"] == "2018-06-29" and len(saved["companies"]) == len(STOCKS)
    words = [*VOCABULARY[120:200], *VOCABULARY[240:250], "brandnew"]
    day, found = similar.nearest(path, words, top=11)
    assert day == "2018-06-29"
    assert [row["ticker"] for row in found[:10]] == STOCKS[10:20]
    # 80 of its 90 words that count, and 120 of the others.
    assert found[0]["alike"] == round(80 / np.sqrt(90 * 120), 3)
    assert found[0]["name"] == "S010 Corp" and found[0]["sector"]
    assert found[10]["ticker"] == "S020"
    # Whoever has no word in common with it is not named.
    assert len(similar.nearest(path, words, top=50)[1]) == 20


def test_a_long_text_is_not_the_first_neighbor_of_a_new_company(tmp_path, monkeypatch):
    monkeypatch.setattr(similar, "COMMON", 1.0)
    kinds = [[f"{kind}{i}" for i in range(20)] for kind in "abcde"]
    rows = {f"{w[0][0]}{n}": w[n : n + 12] for w in kinds for n in (0, 8)}
    rows["LONG"] = [word for w in kinds for word in w]
    companies = [
        {"ticker": name, "name": name, "sector": "x", "words": " ".join(words)}
        for name, words in rows.items()
    ]
    path = tmp_path / "map.json.gz"
    content = json.dumps({"day": "2026-12-31", "companies": companies})
    path.write_bytes(gzip.compress(content.encode()))
    _, found = similar.nearest(path, [word for w in kinds[:3] for word in w[:4]], 11)
    assert [row["ticker"] for row in found[:3]] == ["a0", "b0", "c0"]
    # By likeness alone, the long text would come first.
    long = {row["ticker"]: row["alike"] for row in found}["LONG"]
    assert long > found[0]["alike"]


# Reading from a made-up SEC.


class Site:
    """One company page and one annual report a year for each of three companies."""

    def __init__(self):
        self.asked, self.broken = [], set()

    def get(self, url):
        self.asked.append(url)
        if any(part in url for part in self.broken):
            return Missing(503)
        if url in changes.KNOWN_REPORTS:
            return Reply(page(text(ABOUT)))
        if url.endswith(".json"):
            cik = int(url[-15:-5])
            if cik > 6:
                return Reply({"filings": {}})
            years = range(2013, 2018)
            recent = {
                "form": ["10-K", "10-Q"] * len(years),
                "accessionNumber": [f"{cik}-{y}{x}" for y in years for x in "kq"],
                "acceptanceDateTime": [
                    stamp(date(y, m, 20)) for y in years for m in (2, 5)
                ],
                "reportDate": [f"{y}-01-0{n}" for y in years for n in (1, 2)],
                "items": [""] * 2 * len(years),
                "primaryDocument": ["a.htm"] * 2 * len(years),
            }
            filings = {"recent": recent, "files": []}
            sic = "6770" if cik == 5 else "3571"
            return Reply({"sic": sic, "filings": filings})
        words = text(ABOUT)
        # Company 2 only lists page numbers in 2015.
        body = "see page 3" if "22015k" in url else words
        parts = ("Item 1. Business", body, "Item 1A. Risk Factors", text(OTHER))
        return Reply(page(*parts))


@pytest.fixture
def reading(tmp_path, monkeypatch):
    root = tmp_path / "study"
    (root / "prices").mkdir(parents=True)
    for name in ("SPY", "A", "B", "F", "P", "Q"):
        frame = moved(np.zeros(len(DAYS)))
        # Q trades enough only from 2017 on.
        if name == "Q":
            frame.loc[:"2016-12-31", "Volume"] = 1000.0
        frame.to_csv(root / "prices" / f"{name}.csv")
    rows = [
        {"cik": cik, "ticker": t, "name": n}
        for cik, t, n in (
            (1, "A", "A"),
            (2, "B", "B"),
            (3, "F", "F ETF"),
            (4, "N", "N"),
            (5, "P", "P"),
            (6, "Q", "Q"),
        )
    ]
    text_ = "".join(json.dumps(row) + "\n" for row in rows)
    (root / "companies.jsonl").write_text(text_)
    (root / "through.txt").write_text(str(DAYS[-1]))
    (root / "priced.json").write_text('{"missing": ["N"]}')
    site = Site()
    serve(monkeypatch, site)
    return root, site


def saved(root, cik):
    return json.loads((root / "reports" / f"{cik}.json").read_text())


def test_the_words_of_every_annual_report_are_saved(reading):
    root, site = reading
    assert similar.read(root, edgar=client) == {"companies": 5, "left": 0}
    first = saved(root, 1)
    assert first["sic"] == "3571" and first["note"] is None
    assert [r["accession"] for r in first["reports"]] == [
        f"1-{year}k" for year in range(2013, 2018)
    ]
    assert set(ABOUT) <= set(first["reports"][0]["words"].split())
    assert not set(OTHER) & set(first["reports"][0]["words"].split())
    # Out at 16:30 in New York, and public a little later by our clock.
    assert first["reports"][0]["published"].startswith("2013-02-20T21:")
    second = {r["accession"]: (r["words"], r["why"]) for r in saved(root, 2)["reports"]}
    assert second["2-2015k"] == ("", "no description")
    assert second["2-2016k"][1] is None
    assert (saved(root, 3)["note"], saved(root, 3)["reports"]) == ("fund", [])
    assert (saved(root, 5)["note"], saved(root, 5)["reports"]) == ("blank check", [])
    assert not (root / "reports" / "4.json").exists()
    # The first map of 2017 is drawn in March, with the report of that year.
    assert [r["accession"] for r in saved(root, 6)["reports"]] == ["6-2017k"]
    # Nothing is asked twice.
    asked = len(site.asked)
    similar.read(root, edgar=client)
    assert len(site.asked) == asked


def test_the_words_are_kept_for_a_later_test(reading):
    root, _ = reading
    similar.read(root, edgar=client)
    path = similar.keep_reports(root)
    lines = lzma.decompress(path.read_bytes()).decode().splitlines()
    assert [json.loads(line) for line in lines] == [
        saved(root, cik) for cik in (1, 2, 3, 5, 6)
    ]
    assert [p.name for p in root.glob("reports.jsonl*")] == ["reports.jsonl.xz"]


def test_a_report_that_never_loads_is_given_up_after_three_runs(reading):
    root, site = reading
    site.broken = {"12014k"}
    for left in (1, 1, 0):
        assert similar.read(root, edgar=client)["left"] == left
    lost = [r for r in saved(root, 1)["reports"] if r["why"]]
    assert [(r["accession"], r["why"]) for r in lost] == [("1-2014k", "does not load")]


def test_an_empty_page_is_not_a_report_without_a_description(reading, monkeypatch):
    root, site = reading
    answer = site.get
    monkeypatch.setattr(
        site, "get", lambda u: Reply("<p>Busy</p>") if "12014k" in u else answer(u)
    )
    assert similar.read(root, edgar=client)["left"] == 1


def test_reading_stops_and_goes_on(reading):
    root, _ = reading
    calls = iter([False, True])
    found = similar.read(root, edgar=client, workers=1, until=lambda: next(calls, True))
    assert found["left"] == 4
    assert similar.read(root, edgar=client)["left"] == 0


def test_a_silent_sec_counts_against_nobody(reading):
    root, site = reading
    site.broken = {"sec.gov"}
    with pytest.raises(RuntimeError, match="does not answer"):
        similar.read(root, edgar=client)
    assert not (root / "failures.json").exists()


def test_the_registered_sizes(monkeypatch):
    monkeypatch.undo()
    assert (similar.UNSEEN_FROM, similar.HALFWAY) == (
        date(2022, 1, 1),
        date(2024, 7, 1),
    )
    assert (similar.FIRST, similar.FIRST_MAP) == (date(2013, 1, 1), date(2012, 12, 1))
    assert (similar.REPORTS_FROM, similar.PRICES_FROM) == (
        date(2012, 1, 1),
        date(2011, 1, 3),
    )
    assert similar.OLDEST == timedelta(days=460) == foreign.OLDEST
    assert (similar.LINKED, similar.COMMON, similar.LEAST_LINKED) == (0.01, 0.25, 3)
    assert (similar.HOLD, similar.LONGER, similar.SOONER) == (21, 63, 5)
    assert (similar.LEAST_WORDS, similar.DRAWS) == (200, 5000)
    assert (similar.MOST_UNREADABLE, similar.MOST_WITHOUT_PART) == (0.02, 0.15)
    assert (similar.FEWEST_A_MONTH, foreign.MOST_WITHOUT_PRICES) == (500, 0.15)
    assert earnings.TIERS[-1][1] == 2e6 and similar.FORMS == ("10-K",)


def test_the_commands_lead_to_the_functions(tmp_path, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(cli, "Edgar", lambda **k: "sec")
    for name in ("collect", "save_prices", "read", "measure"):
        monkeypatch.setattr(
            similar, name, lambda *a, name=name, **k: called.append((name, a, k)) or {}
        )
    for command in ("collect --only V MA", "prices", "read", "measure"):
        words = f"similar-{command}".split()
        monkeypatch.setattr(sys, "argv", ["archer.events", str(tmp_path), *words])
        cli.main()
        assert json.loads(capsys.readouterr().out) == {}
    assert [c[0] for c in called] == ["collect", "save_prices", "read", "measure"]
    assert called[0][1:] == (("sec", tmp_path), {"only": ["V", "MA"]})
    assert called[2][2]["edgar"]() == "sec"
