"""Filings of the week, from an invented SEC."""

from datetime import UTC, date, datetime, timedelta

import pytest
import requests
from test_unseen import Missing

from archer.ideas import filings

# Already June 17 in London, still June 16 in New York.
NOW = datetime(2026, 6, 17, 2, tzinfo=UTC)
TODAY = date(2026, 6, 16)
WEEK = TODAY - timedelta(days=7)
SINCE = TODAY - timedelta(days=371)


def at(day, clock="15:00:00"):
    return f"{day}T{clock}.000Z"


def page(*rows, older=False):
    """Each row is a form, its time and, for some, items."""
    recent = {
        "form": [r[0] for r in rows],
        "acceptanceDateTime": [r[1] for r in rows],
        "items": [r[2] if len(r) > 2 else "" for r in rows],
        "accessionNumber": [f"0000000001-26-{i:06d}" for i in range(len(rows))],
        "primaryDocument": [f"doc{i}.htm" for i in range(len(rows))],
    }
    files = [{"name": "older.json"}] if older else []
    return {"filings": {"recent": recent, "files": files}}


class Sec:
    def __init__(self, pages=None):
        self.pages, self.asked = pages or {}, []

    def about(self, cik):
        self.asked.append(cik)
        found = self.pages.get(cik, page())
        if isinstance(found, int):
            raise requests.HTTPError(str(found), response=Missing(found))
        return found


def companies(count=1):
    return [
        {"ticker": f"T{i}", "cik": str(i), "name": f"T{i} Inc"}
        for i in range(1, count + 1)
    ]


def count(sec, rows=None):
    return filings.count(sec, rows or companies(), lambda: NOW)


def kind(result, name):
    return next(k for k in result["kinds"] if k["kind"] == name)


def old(form, number, items=""):
    """Filings spread over the year before the week."""
    return [(form, at(WEEK - timedelta(days=1 + 7 * i)), items) for i in range(number)]


def test_the_week_and_the_year_before_it():
    rows = [
        ("A", at(TODAY, "05:00:00")),  # today in New York
        ("A", at(TODAY, "03:00:00")),  # yesterday evening there
        ("A", at(WEEK)),
        ("A", at(WEEK, "03:00:00")),  # the evening before the week
        ("A", at(SINCE)),
        ("A", at(SINCE - timedelta(days=1))),
    ]
    # A company that filed only this week is not one of the year's companies.
    pages = {
        1: page(*rows),
        2: page(("A", at(WEEK))),
        3: page(("A", at(TODAY, "05:00:00"))),
    }
    result = count(Sec(pages), companies(3))
    assert kind(result, "A") == {
        "kind": "A",
        "last_year": 2,
        "companies": 1,
        "this_week": 2,
        "usual_week": round(2 / 52, 2),
        "busiest_week": 1,
        "flagged": False,
    }
    assert (result["from"], result["to"]) == ("2026-06-09", "2026-06-15")
    assert result["companies_counted"] == 3


def test_kinds_and_examples_by_hand():
    # Two companies filed 4.02 in the same week last year. Now it is three.
    pages = {
        1: page(*old("8-K", 6, "4.02"), ("8-K", at(WEEK), "4.02,9.01,4.02")),
        2: page(*old("8-K", 1, "4.02"), ("8-K", at(WEEK + timedelta(days=1)), "4.02")),
        3: page(("8-K", at(WEEK + timedelta(days=2)), "4.02"), ("10-K/A", at(WEEK))),
    }
    result = count(Sec(pages), companies(3))
    assert [k["kind"] for k in result["kinds"]] == ["10-K/A", "8-K 4.02", "8-K 9.01"]
    hit = kind(result, "8-K 4.02")
    examples = hit.pop("examples")
    assert hit == {
        "kind": "8-K 4.02",
        "last_year": 7,
        "companies": 2,
        "this_week": 3,
        "usual_week": round(7 / 52, 2),
        "busiest_week": 2,
        "flagged": True,
    }
    assert [e["ticker"] for e in examples] == ["T3", "T2", "T1"]
    assert examples[2] == {
        "ticker": "T1",
        "name": "T1 Inc",
        "accepted": "2026-06-09T15:00:00+00:00",
        "url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000006/doc6.htm",
    }
    # Only the kind with 5 or more in the year was tested.
    assert result["looked_at"] == 1 and result["by_luck"] == 0.0
    assert [(r["kind"], r["last_year"], r["this_week"]) for r in result["rare"]] == [
        ("10-K/A", 0, 1),
        ("8-K 9.01", 0, 1),
    ]


def test_an_item_named_twice_is_one_filing():
    result = count(Sec({1: page(*old("8-K", 1, "4.02,4.02"))}))
    assert kind(result, "8-K 4.02")["last_year"] == 1


@pytest.mark.parametrize(("new", "flagged"), [(3, False), (4, True)])
def test_a_flag_beats_the_busiest_week(new, flagged):
    before = {i: old("D", 5) for i in range(1, 4)}
    pages = {i: page(*before.get(i, []), ("D", at(WEEK))) for i in range(1, new + 1)}
    result = count(Sec(pages), companies(4))
    assert kind(result, "D")["busiest_week"] == 3
    assert kind(result, "D")["flagged"] is flagged
    assert ("examples" in kind(result, "D")) is flagged


def test_every_week_of_the_year_is_looked_at():
    # The first and the last day of the year before are in the first and last week.
    for day in (SINCE, WEEK - timedelta(days=1)):
        busy = {i: page(("D", at(day)), *old("D", 2)[1:]) for i in range(1, 4)}
        now = {i: page(("D", at(WEEK))) for i in range(4, 7)}
        result = count(Sec(busy | now), companies(6))
        assert kind(result, "D")["busiest_week"] == 3
        assert not kind(result, "D")["flagged"]


def test_one_company_that_files_often_is_one_company():
    rows = old("D", 5) + [("D", at(WEEK))] * 9
    result = count(Sec({1: page(*rows)}))
    assert kind(result, "D")["this_week"] == 1 and not kind(result, "D")["flagged"]


@pytest.mark.parametrize(("new", "flagged"), [(2, False), (3, True)])
def test_at_least_three_to_be_unusual(new, flagged):
    pages = {i: page(("D", at(WEEK))) for i in range(2, new + 2)}
    result = count(Sec({1: page(*old("D", 5))} | pages), companies(4))
    assert kind(result, "D")["busiest_week"] == 1
    assert kind(result, "D")["flagged"] is flagged
    assert result["rare"] == []


def test_the_number_expected_by_luck_is_one_in_53_kinds():
    rows = [row for i in range(29) for row in old(f"K{i}", 5)]
    result = count(Sec({1: page(*rows)}))
    assert result["looked_at"] == 29 and result["by_luck"] == 0.5


def test_four_in_a_year_is_rare():
    pages = {i: page(("D", at(WEEK))) for i in range(2, 5)}
    result = count(Sec({1: page(*old("D", 4))} | pages), companies(4))
    assert not kind(result, "D")["flagged"] and result["looked_at"] == 0
    assert result["rare"][0]["last_year"] == 4


def test_a_shared_cik_is_asked_once():
    sec = Sec({1: page(("D", at(WEEK)))})
    rows = companies() + [{"ticker": "T1B", "cik": "1", "name": "T1 Inc"}]
    result = count(sec, rows)
    assert sec.asked == [1] and result["companies_counted"] == 1
    assert kind(result, "D")["this_week"] == 1


@pytest.mark.parametrize(
    ("older", "oldest", "cut"),
    [(True, SINCE, 0), (True, SINCE + timedelta(days=1), 1), (False, WEEK, 0)],
)
def test_a_list_that_is_too_short_is_left_out(older, oldest, cut):
    short = page(("D", at(oldest)), older=older)
    result = count(Sec({1: short, 2: page(("E", at(WEEK)))}), companies(2))
    assert result["cut_short"] == cut and result["companies_counted"] == 2 - cut
    assert ("D" in [k["kind"] for k in result["kinds"]]) is not bool(cut)


@pytest.mark.parametrize("bad", [500, 404, {"name": "x"}, "uneven"])
def test_a_failed_page_is_counted_and_adds_nothing(bad):
    if bad == "uneven":
        bad = page(("D", at(WEEK)), ("D", at(WEEK)))
        bad["filings"]["recent"]["items"].pop()
    result = count(Sec({3: bad}), companies(10))
    assert result["failed"] == 1 and result["companies_counted"] == 9
    assert result["kinds"] == []


def test_more_than_a_tenth_failing_stops_the_run():
    assert count(Sec({1: 404, 11: 404}), companies(20))["failed"] == 2
    with pytest.raises(RuntimeError, match="does not answer"):
        count(Sec({1: 404, 11: 404, 15: 404}), companies(20))


def test_five_failures_in_a_row_stop_the_run():
    rows = companies(100)
    four = count(Sec(dict.fromkeys(range(1, 5), 500)), rows)
    assert four["failed"] == 4
    sec = Sec(dict.fromkeys(range(1, 6), 500))
    with pytest.raises(RuntimeError, match="does not answer"):
        count(sec, rows)
    assert len(sec.asked) == 5
    # Missing pages are not a sign that the SEC is down.
    assert count(Sec(dict.fromkeys(range(1, 6), 404)), rows)["failed"] == 5
    # Nor are failures with a good page between them.
    bad = dict.fromkeys([1, 2, 3, 4, 6], 500)
    assert count(Sec(bad), rows)["failed"] == 5


def test_nothing_to_count_is_an_error():
    with pytest.raises(ValueError, match="No companies"):
        filings.count(Sec(), [], lambda: NOW)
    with pytest.raises(ValueError, match="year of filings"):
        count(Sec({1: page(("D", at(WEEK)), older=True)}))
