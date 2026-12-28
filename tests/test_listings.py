import gzip
import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
import requests
from test_unseen import Missing

from archer.events import listings
from archer.events.edgar import index_rows, named_rows

NOW = datetime(2026, 6, 16, 12, tzinfo=UTC)
TODAY = date(2026, 6, 16)

FINAL = """
Prospectus
10,000,000 Shares
Example Robotics, Inc.
We are offering 10,000,000 shares of our Class A common stock.
The initial public offering price is $19.00 per share.
Initial public offering price
$
19.00
$
190,000,000
We, our directors and our officers have agreed with the underwriters that, until 180
days after the date of this prospectus, we and they will not, without the prior written
consent of the representatives, sell or offer any shares.
Prospectus dated June 11, 2026.
"""


def failure(status):
    return requests.HTTPError(str(status), response=Missing(status))


def filings(*rows, older=False):
    """A company page. Each row is a form, its day and, for some, an accession."""
    recent = {
        "form": [r[0] for r in rows],
        "filingDate": [r[1] for r in rows],
        "accessionNumber": [r[2] for r in rows],
        "primaryDocument": [f"{r[2]}.htm" for r in rows],
    }
    files = [{"name": "older.json"}] if older else []
    return {"recent": recent, "files": files}


class Sec:
    """An invented list of filings, company pages and documents."""

    def __init__(self):
        self.lines, self.pages, self.texts = [], {}, {}
        self.asked, self.opened, self.quarters = [], [], []
        self.closed, self.down = {}, set()
        self.count = 0
        self.filed(999, "Daily Filer", "8-K", "2026-06-15")

    def filed(self, cik, name, form, day):
        self.count += 1
        accession = f"0000000000-26-{self.count:06d}"
        self.lines.append((cik, name, form, day, accession))
        page = self.pages.setdefault(cik, self.page(name))
        for key, value in zip(
            ("form", "filingDate", "accessionNumber", "primaryDocument"),
            (form, day, accession, f"{accession}.htm"),
            strict=True,
        ):
            page["filings"]["recent"][key].append(value)
        return accession

    def page(self, name):
        return {
            "name": name,
            "sic": "3571",
            "sicDescription": "Computers",
            "tickers": ["EXA"],
            "exchanges": ["Nasdaq"],
            "filings": filings(),
        }

    def ipo(self, cik, name="Example Robotics, Inc.", day="2026-06-12", text=FINAL):
        self.filed(cik, name, "S-1", "2026-05-20")
        accession = self.filed(cik, name, "424B4", day)
        self.texts[cik] = text
        return accession

    def _get(self, url):
        year, quarter = url.split("full-index/")[1].split("/")[:2]
        key = int(year), int(quarter[3])
        self.quarters.append(key)
        if key in self.closed:
            raise failure(self.closed[key])
        rows = [
            f"{cik}|{name}|{form}|{day}|edgar/data/{cik}/{accession}.txt"
            for cik, name, form, day, accession in self.lines
            if (int(day[:4]), (int(day[5:7]) + 2) // 3) == key
        ]
        text = "CIK|Company Name|Form Type|Date Filed|Filename\n" + "\n".join(rows)
        return SimpleNamespace(content=gzip.compress(text.encode("latin-1")))

    def about(self, cik):
        self.asked.append(cik)
        if cik in self.down:
            raise requests.ConnectionError("secret address")
        return self.pages[cik]

    def document(self, url):
        cik = int(url.split("/data/")[1].split("/")[0])
        self.opened.append(cik)
        found = self.texts[cik]
        if isinstance(found, int):
            raise failure(found)
        return found


@pytest.fixture
def sec():
    return Sec()


def night(sec, root, names=("OpenAI",), now=NOW):
    sec.asked.clear()
    sec.opened.clear()
    return listings.run(root, names=names, edgar=sec, clock=lambda: now)


def state(root):
    return json.loads((root / listings.STATE).read_text(encoding="utf8"))


def company(root, cik):
    return state(root)["companies"][str(cik)]


def reasons(root):
    return [reason for reason, _ in state(root)["left"].values()]


def test_names_are_read_and_the_saved_rows_stay_the_same(sec):
    sec.filed(1, "A|B Corp", "S-1", "2026-06-01")
    sec.filed(2, "Some Corp", "S-1", "2026-06-02")
    (row,) = named_rows(sec, 2026, 2, ("S-1",))
    assert row["name"] == "Some Corp"
    (plain,) = index_rows(sec, 2026, 2, ("S-1",))
    assert list(plain) == ["cik", "form", "filed", "accession"]


@pytest.mark.parametrize(
    "text, price",
    [
        ("The initial public offering price is $135.00 per share.", 135.0),
        ("The initial public offering price per share is $19.00.", 19.0),
        ("The initial public offering price will be $24.00 per share.", 24.0),
        ("Initial public offering price\n$\n15.00\n$\n150,000,000", 15.0),
        ("Initial public offering price ........ $ 15.00 $ 150,000,000", 15.0),
        ("The assumed initial public offering price is $15.00 per share.", None),
        ("Assumed initial public offering price $15.00 $150,000,000", None),
        ("If the initial public offering price is $20.00 higher, we get more.", None),
        ("The initial public offering price is $19.00 higher.", None),
        ("If the actual initial public offering price is $18.00 per share.", None),
        ("Estimated initial public offering price $15.00 $150,000,000", None),
        ("Initial public offering price $15.00 to $17.00 per share.", None),
        (
            "The initial public offering price is $19.00 per share. "
            "The initial public offering price is $20.00 per share.",
            None,
        ),
    ],
)
def test_price(text, price):
    assert listings.facts(text).price == price


def test_the_total_comes_from_the_table_also_when_holders_sell():
    text = (
        "35,398,619 Shares\n"
        "We are offering 30,000,000 shares of our Class A common stock. The selling "
        "stockholders identified in this prospectus are offering an additional "
        "5,398,619 shares.\n"
        "Public offering price $ 10.00 $ 353,986,190"
    )
    found = listings.facts(text)
    assert (found.price, found.raised) == (10.0, 353986190.0)


def test_without_a_table_the_total_needs_a_company_that_sells_alone():
    price = "The initial public offering price is $10.00 per share. "
    alone = price + "Cerebras Systems Inc. is offering 30,000,000 shares of stock."
    assert listings.facts(alone).raised == 300_000_000.0
    shared = alone + " The selling stockholders are offering more."
    assert listings.facts("35,398,619 Shares\n" + shared).raised is None
    assert listings.facts("30,000,000 Shares\n" + price).raised == 300_000_000.0


def test_no_total_is_worked_out_when_holders_sell_too():
    text = (
        "The initial public offering price is $4.00 per share. We are offering "
        "10,000,000 shares. The selling stockholders are offering 5,000,000 shares."
    )
    assert listings.facts(text).raised is None


def test_a_fee_column_is_not_a_total():
    found = listings.facts("Public offering price $15.00 $1.05")
    assert (found.price, found.raised) == (None, None)


@pytest.mark.parametrize(
    "text, day",
    [
        ("Prospectus dated January 28, 2026.", date(2026, 1, 28)),
        ("Prospectus Dated June 11, 2026.", date(2026, 6, 11)),
        ("Cover\nJune 11, 2026\nMore", date(2026, 6, 11)),
        ("We were founded on June 11, 2026 in Delaware.", None),
    ],
)
def test_date(text, day):
    assert listings.facts(text).dated == day


AFTER = "after the date of this prospectus"
LOCK = f"Our holders agreed that they will not sell any shares for 180 days {AFTER}."
SHORT = f"We agreed not to sell any shares for 90 days {AFTER}."


def lockup(text):
    found = listings.facts(text)
    return found.lockup_days, found.staged


@pytest.mark.parametrize(
    "text, days",
    [
        (
            "We have agreed with the underwriters that, until 180 days after the date "
            "of this prospectus, we and they will not, without the prior written "
            "consent of the bank, sell any shares.",
            180,
        ),
        (
            f"Our officers agreed not to sell any shares for a period of 180 days "
            f"{AFTER}.",
            180,
        ),
        (
            "Under lock-up agreements, holders may not sell during the period ending "
            "on the 180th day after the date of the final prospectus.",
            180,
        ),
        (
            "Each holder agreed not to sell for one hundred eighty (180) days from "
            "the closing of this offering.",
            180,
        ),
        (f"A market stand-off says holders will not sell for 60 days {AFTER}.", 60),
        (f"A lock-up says holders will not sell for 59 days {AFTER}.", None),
        (f"Holders will not sell any shares for 180 days {AFTER}.", None),
        (f"Holders signed lock-up agreements for 180 days {AFTER}.", None),
        (f"We agreed that we will not pay dividends for 180 days {AFTER}.", None),
        (
            "The lender agreed that it may not sell the note within 360 days.",
            None,
        ),
        (
            "Holders agreed not to sell for 180 days after June 11, 2026. "
            "Prospectus dated June 11, 2026.",
            180,
        ),
        (
            "Holders agreed not to sell for 180 days after June 1, 2026. "
            "Prospectus dated June 11, 2026.",
            None,
        ),
        (
            f"All dealers agreed not to sell for 180 days {AFTER}.",
            None,
        ),
        (
            "We agreed that the underwriters have an option to purchase up to 100 "
            f"shares and will not sell them for 90 days {AFTER}.",
            None,
        ),
        (
            "The representative's warrants may not be sold under our agreement, and "
            f"holders will not transfer them for 180 days {AFTER}.",
            None,
        ),
        (
            f"Under Rule 144, holders may not sell for 90 days {AFTER}.",
            None,
        ),
        (
            f"Holders agreed that Rule 701 shares may not be sold for 90 days {AFTER}.",
            90,
        ),
        (
            f"Under the lock-up, Rule 144 shares may not be sold for 90 days {AFTER}.",
            None,
        ),
        (f"After the lock-up of 90 days {AFTER}, holders may sell.", None),
        (f"Holders agreed not to sell before the 181st day {AFTER}.", None),
        (f"{LOCK} We agreed to offer new shares to staff for one year.", 180),
        (f"Holders agreed not to sell for one hundred eighty days {AFTER}.", None),
        (
            f"{SHORT} Holders agreed not to sell for one hundred eighty days {AFTER}.",
            None,
        ),
    ],
)
def test_lockup(text, days):
    assert lockup(text) == (days, None if days is None else False)


@pytest.mark.parametrize(
    "other",
    [
        "A holder will pay no tax on a sale unless present for 183 days or more.",
        "If we do not comply within 180 days, our shares may not be sold on Nasdaq.",
        "The representative's warrants will not be sold or transferred for a period "
        "of 180 days from the commencement of sales.",
        "The lender may not transfer the note within 360 days.",
        f"Through and including July 6, 2026 (the 25th day {AFTER}), all dealers may "
        "be required to deliver a prospectus.",
    ],
)
def test_other_rules_do_not_change_the_lockup(other):
    assert lockup(f"{SHORT} {other}") == (90, False)


@pytest.mark.parametrize("length", ["one year", "twelve months", "12 months"])
def test_a_lockup_in_months_or_years_empties_the_whole_reading(length):
    other = f"Our founder agreed not to sell any shares for {length} {AFTER}."
    assert lockup(f"{LOCK} {other}") == (None, None)


@pytest.mark.parametrize(
    "other",
    [
        "We agreed with the lender that we may not sell this plant for three years.",
        "They agreed not to compete or to offer such services for twelve months.",
    ],
)
def test_the_years_of_another_contract_do_not_matter(other):
    assert lockup(f"{LOCK} {other}") == (180, False)


@pytest.mark.parametrize(
    "bank", ["J.P. Morgan Securities LLC", "Citibank, N.A. and us"]
)
def test_the_full_stops_of_a_bank_do_not_cut_the_sentence(bank):
    text = (
        f"Our holders agreed with {bank} not to sell any shares for 180 days {AFTER}."
    )
    assert lockup(text) == (180, False)


def test_an_end_that_waits_for_a_report_is_not_known():
    text = (
        f"Our holders agreed not to sell until the later of 180 days {AFTER} and our "
        "second earnings report."
    )
    assert lockup(text)[0] is None


def test_a_tax_exception_cannot_leave_a_shorter_lockup():
    long = f"Our holders agreed not to sell, except to pay a tax, for 180 days {AFTER}."
    assert lockup(f"{SHORT} {long}") == (None, None)
    assert lockup(f"{LOCK} {long}") == (180, False)


def test_a_longer_lockup_for_some_is_the_one_that_frees_everyone():
    text = (
        "Our holders agreed that they will not sell shares for 365 days (or 180 days "
        "in the case of our independent directors) after March 19, 2026. "
        "Prospectus dated March 19, 2026."
    )
    assert lockup(text) == (365, True)
    assert lockup(f"{SHORT} {LOCK}") == (180, False)


@pytest.mark.parametrize(
    "extra, staged",
    [
        (f"September 10, 2026 (91st day {AFTER})", True),
        (f"August 10, 2026 (the 60th day {AFTER})", True),
        (f"August 9, 2026 (the 59th day {AFTER})", False),
        (f"December 9, 2026 (the 181st day {AFTER})", False),
        (
            "Shares are released from the terms of the Lock-up Agreement at 6:00 a.m. "
            "Eastern Time on the second Trading Day after the Company publicly "
            "announces its earnings.",
            True,
        ),
        (
            "After we announce our earnings, 15% of the shares of employees will be "
            "released from the lock-up agreements.",
            True,
        ),
        ("We extend the lock-up period if we issue an earnings release.", False),
        (f"December 8, 2026 (the 180th day {AFTER})", False),
        ("See Early Release.", True),
        ("This is the Tier 1 Release Date.", True),
    ],
)
def test_some_holders_are_free_earlier(extra, staged):
    assert lockup(f"{LOCK} {extra}") == (180, staged)


@pytest.mark.parametrize(
    "text",
    [
        "Per Unit\nEach unit consisting of one share and one warrant\n"
        "Initial public offering price $ 5.00 $ 10,000,000",
        "2,000,000 Units consisting of 2,000,000 Shares and 2,000,000 Warrants\n"
        "Initial public offering price $ 5.00 $ 10,000,000",
    ],
)
def test_a_unit_with_a_warrant_has_no_share_price(text):
    assert listings.facts(text).price is None


@pytest.mark.parametrize(
    "word", ["American Depositary Shares", "one ADS", "2,000,000 units"]
)
def test_no_total_is_worked_out_for_depositary_shares_or_units(word):
    text = (
        "10,000,000 Shares\nThe initial public offering price is $4.00 per share. "
        f"This covers {word}."
    )
    found = listings.facts(text)
    assert (found.price, found.raised) == (4.0, None)


@pytest.mark.parametrize(
    "day, months, then",
    [
        (date(2026, 8, 31), 6, date(2027, 2, 28)),
        (date(2027, 8, 31), 6, date(2028, 2, 29)),
        (date(2026, 1, 31), 1, date(2026, 2, 28)),
        (date(2026, 12, 15), 1, date(2027, 1, 15)),
    ],
)
def test_months_end_on_the_last_day_of_a_short_month(day, months, then):
    assert listings.add_months(day, months) == then


def test_dates_follow_from_the_price_day():
    found = listings.dates({"priced": "2026-06-11", "lockup_days": 180})
    assert found == {
        "insiders_free": "2026-12-08",
        "lag_from": "2026-12-11",
        "lag_to": "2028-06-11",
        "rated_from": "2027-07-11",
    }
    assert set(listings.dates({"priced": None, "lockup_days": 180}).values()) == {None}
    unknown = listings.dates({"priced": "2026-06-11", "lockup_days": None})
    assert unknown["insiders_free"] is None and unknown["lag_from"]


@pytest.mark.parametrize(
    "name, named",
    [
        ("OPENAI GROUP PBC", True),
        ("Open-AI, Inc.", True),
        ("NOT OPENAI LLC", False),
        ("OpenAir Inc", False),
    ],
)
def test_a_name_counts_only_at_the_start(name, named):
    assert listings.is_named(name, 7, ["OpenAI"]) is named


def test_a_number_is_the_sec_company_number():
    assert not listings.is_named("Anything", 2, ["²"])
    assert listings.is_named("Anything", 1181412, [" 1181412 "])
    assert not listings.is_named("1181412 Corp", 5, ["1181412"])


def test_a_new_listing_is_read_once(sec, tmp_path):
    sec.ipo(1)
    report = night(sec, tmp_path)
    assert report["new"] == ["Example Robotics, Inc."]
    assert report["followed"] == 1 and report["problems"] == []
    assert report["through"] == "2026-06-15"
    found = company(tmp_path, 1)
    assert found["priced"] == "2026-06-11"
    assert (found["price"], found["raised"]) == (19.0, 190_000_000.0)
    assert (found["lockup_days"], found["staged"]) == (180, False)
    assert found["filed"] == "2026-05-20"
    assert (found["ticker"], found["exchange"]) == ("EXA", "Nasdaq")
    assert found["named"] is False and "industry" not in found
    assert "form" not in found
    assert found["filing"].endswith("0000000000-26-000002.htm")
    assert found["prospectus"].endswith("0000000000-26-000003.htm")

    again = night(sec, tmp_path)
    assert (sec.asked, sec.opened, again["new"]) == ([], [], [])
    assert company(tmp_path, 1) == found


@pytest.mark.parametrize("day", ["2026-06-13", "2026-05-11"])
def test_a_date_that_cannot_be_the_price_day_is_not_used(sec, tmp_path, day):
    words = date.fromisoformat(day).strftime("%B %d, %Y")
    sec.ipo(1, text=FINAL.replace("June 11, 2026", words))
    night(sec, tmp_path)
    assert company(tmp_path, 1)["priced"] == "2026-06-12"


@pytest.mark.parametrize(
    "text",
    [
        "Nothing that can be read.",
        "The initial public offering price is $4.00 per share.",
    ],
)
def test_an_unread_listing_is_named(sec, tmp_path, text):
    sec.ipo(1, text=text)
    report = night(sec, tmp_path)
    assert report["unread"] == ["Example Robotics, Inc."]
    assert company(tmp_path, 1)["priced"] == "2026-06-12"


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"sic": "6770"}, "blank check company"),
        ({"sic": "6221"}, "fund"),
        ({"older": True}, "public before"),
        ({"report": "2026-06-11"}, "public before"),
        ({"foreign": "2026-06-11"}, "public before"),
        ({"unregistered": True}, "no registration"),
    ],
)
def test_others_are_left_out_and_not_asked_again(sec, tmp_path, change, reason):
    sec.ipo(1)
    page = sec.pages[1]
    if "sic" in change:
        page["sic"] = change["sic"]
    if "older" in change:
        page["filings"]["files"] = [{"name": "older.json"}]
    if "report" in change:
        sec.filed(1, "Example", "10-K", change["report"])
    if "foreign" in change:
        sec.filed(1, "Example", "40-F", change["foreign"])
    if "unregistered" in change:
        page["filings"]["recent"]["form"][0] = "8-A12B"
    report = night(sec, tmp_path)
    assert report["followed"] == 0 and sec.opened == []
    assert reasons(tmp_path) == [reason]
    night(sec, tmp_path)
    assert sec.asked == []


def test_a_report_on_the_prospectus_day_is_not_earlier(sec, tmp_path):
    sec.ipo(1)
    sec.filed(1, "Example", "10-Q", "2026-06-12")
    assert night(sec, tmp_path)["followed"] == 1


def test_a_second_prospectus_changes_nothing(sec, tmp_path):
    sec.ipo(1)
    sec.filed(1, "Example Robotics, Inc.", "424B4", "2026-06-15")
    night(sec, tmp_path)
    first = company(tmp_path, 1)
    assert first["prospectus"].endswith("000003.htm")
    sec.filed(1, "Example Robotics, Inc.", "424B1", "2026-06-15")
    night(sec, tmp_path)
    assert (sec.asked, sec.opened) == ([], [])
    assert company(tmp_path, 1) == first


@pytest.mark.parametrize("days, kept", [(30, True), (31, False)])
def test_a_company_without_a_ticker_gets_30_days(sec, tmp_path, days, kept):
    day = TODAY - timedelta(days=days)
    sec.ipo(1, day=str(day))
    sec.pages[1]["tickers"], sec.pages[1]["exchanges"] = [], []
    report = night(sec, tmp_path)
    assert report["followed"] == kept and report["new"] == []
    assert reasons(tmp_path) == ([] if kept else ["not on an exchange"])
    assert sec.opened == ([1] if kept else [])


def test_a_ticker_that_comes_later_is_news(sec, tmp_path):
    sec.ipo(1)
    sec.pages[1]["exchanges"] = ["OTC"]
    assert night(sec, tmp_path)["new"] == []
    sec.pages[1]["exchanges"] = ["NYSE"]
    report = night(sec, tmp_path)
    assert report["new"] == ["Example Robotics, Inc."]
    assert sec.asked == [1] and sec.opened == []
    assert company(tmp_path, 1)["exchange"] == "NYSE"


@pytest.mark.parametrize("status", [403, 404])
def test_a_missing_page_is_tried_for_ten_more_nights(sec, tmp_path, status):
    sec.ipo(1, text=status)
    for n in range(10):
        report = night(sec, tmp_path, now=NOW + timedelta(days=n))
        assert sec.opened == [1] and report["waiting"] == 0
        night(sec, tmp_path, now=NOW + timedelta(days=n))
        assert sec.opened == []
    report = night(sec, tmp_path, now=NOW + timedelta(days=10))
    assert sec.opened == []
    assert report["unread"] == ["Example Robotics, Inc."]


@pytest.mark.parametrize("status", [403, 404])
def test_a_company_page_gone_for_ten_nights_is_left_out(sec, tmp_path, status):
    sec.ipo(1)
    about = sec.about

    def gone(cik):
        raise failure(status)

    sec.about = gone
    for n in range(9):
        night(sec, tmp_path, now=NOW + timedelta(days=n))
        report = night(sec, tmp_path, now=NOW + timedelta(days=n))
        assert report["waiting"] == 1
        assert all("ends on" in p for p in report["problems"])
        assert reasons(tmp_path) == []
    report = night(sec, tmp_path, now=NOW + timedelta(days=9))
    assert reasons(tmp_path) == ["no company page"]
    assert report["waiting"] == 0 and state(tmp_path)["retry"] == {}
    sec.about = about
    assert night(sec, tmp_path, now=NOW + timedelta(days=10))["followed"] == 0


def test_only_missing_pages_in_a_row_count(sec, tmp_path):
    sec.ipo(1)
    about = sec.about

    def answers(error):
        def fail(cik):
            raise error

        return fail

    # A broken network says nothing about the page.
    for n in range(12):
        sec.about = answers(requests.ConnectionError("down"))
        night(sec, tmp_path, now=NOW + timedelta(days=n))
    assert state(tmp_path)["missing"] == {}
    for n in range(12, 21):
        sec.about = answers(failure(404))
        night(sec, tmp_path, now=NOW + timedelta(days=n))
    assert state(tmp_path)["missing"]["1"][0] == 9 and reasons(tmp_path) == []
    sec.about = about
    assert night(sec, tmp_path, now=NOW + timedelta(days=21))["followed"] == 1
    assert state(tmp_path)["missing"] == {}


def test_a_failure_is_saved_before_the_next_company(sec, tmp_path):
    sec.ipo(1)
    sec.ipo(2)
    about = sec.about

    def stop(cik):
        if cik == 2:
            raise KeyboardInterrupt
        return about(cik)

    sec.down, sec.about = {1}, stop
    with pytest.raises(KeyboardInterrupt):
        night(sec, tmp_path)
    assert list(state(tmp_path)["retry"]) == ["1"]


def test_a_price_after_a_withdrawal_clears_it(sec, tmp_path):
    sec.filed(1, "OpenAI", "S-1", "2026-06-01")
    sec.filed(1, "OpenAI", "RW", "2026-06-02")
    night(sec, tmp_path)
    sec.filed(1, "OpenAI", "424B4", "2026-06-12")
    sec.texts[1] = FINAL
    night(sec, tmp_path)
    found = company(tmp_path, 1)
    assert found["priced"] == "2026-06-11" and found["withdrawn"] is None


def test_companies_that_file_together_are_kept_apart(sec, tmp_path):
    accession = sec.ipo(20, name="Real Listed Inc")
    sec.lines.append((10, "Real Operating LLC", "424B4", "2026-06-12", accession))
    sec.pages[10] = sec.page("Real Operating LLC")
    sec.pages[10]["filings"]["files"] = [{"name": "older.json"}]
    report = night(sec, tmp_path)
    assert report["followed"] == 1 and report["waiting"] == 0
    assert state(tmp_path)["left"] == {
        f"{accession} 10": ["public before", "2026-06-12"]
    }
    assert night(sec, tmp_path)["waiting"] == 0 and sec.asked == []
    assert state(tmp_path)["retry"] == {}


def test_a_retry_with_nothing_left_to_do_is_dropped(sec, tmp_path):
    sec.filed(1, "OpenAI", "S-1", "2026-06-01")
    sec.down = {1}
    assert night(sec, tmp_path)["waiting"] == 1
    night(sec, tmp_path, names=())
    assert state(tmp_path)["retry"] == {}


def test_a_named_company_that_was_public_is_left_out(sec, tmp_path):
    sec.filed(1, "OpenAI", "10-K", "2026-03-01")
    sec.filed(1, "OpenAI", "S-1", "2026-06-01")
    assert night(sec, tmp_path)["followed"] == 0
    assert reasons(tmp_path) == ["public before"]
    night(sec, tmp_path)
    assert sec.asked == []


def test_a_named_number_and_kind(sec, tmp_path):
    sec.filed(1181412, "Unguessable Legal Name", "S-1", "2026-06-01")
    sec.pages[1181412]["sic"] = "6770"
    assert night(sec, tmp_path, names=("1181412",))["followed"] == 1


def test_a_named_company_is_followed_from_its_registration(sec, tmp_path):
    sec.filed(1, "OPENAI GROUP PBC", "S-1", "2026-06-01")
    report = night(sec, tmp_path)
    assert report["new"] == ["OPENAI GROUP PBC"]
    found = company(tmp_path, 1)
    assert found["named"] and found["priced"] is None and found["ticker"] is None
    night(sec, tmp_path)
    assert sec.asked == []

    sec.filed(1, "OPENAI GROUP PBC", "424B4", "2026-06-15")
    sec.texts[1] = FINAL
    assert night(sec, tmp_path)["new"] == ["OPENAI GROUP PBC"]
    found = company(tmp_path, 1)
    assert found["priced"] == "2026-06-11" and found["filed"] == "2026-06-01"


def test_a_company_that_is_not_named_waits_for_its_prospectus(sec, tmp_path):
    sec.filed(1, "Quiet Corp", "S-1", "2026-06-01")
    assert night(sec, tmp_path)["followed"] == 0
    assert sec.asked == []


def test_a_withdrawal_and_a_new_try(sec, tmp_path):
    sec.filed(1, "OpenAI", "S-1", "2026-06-01")
    sec.filed(1, "OpenAI", "RW", "2026-06-10")
    night(sec, tmp_path)
    assert company(tmp_path, 1)["withdrawn"] == "2026-06-10"
    sec.filed(1, "OpenAI", "S-1/A", "2026-06-12")
    night(sec, tmp_path)
    found = company(tmp_path, 1)
    # Another registration still stands, so the company has not given up.
    assert (found["withdrawn"], found["filed"]) == (None, "2026-06-01")
    sec.filed(1, "OpenAI", "RW", "2026-06-13")
    again = sec.filed(1, "OpenAI", "S-1", "2026-06-15")
    night(sec, tmp_path)
    found = company(tmp_path, 1)
    assert found["withdrawn"] is None and found["filed"] == "2026-06-15"
    assert again in found["filing"]
    night(sec, tmp_path)
    assert company(tmp_path, 1) == found


@pytest.mark.parametrize(
    "lines, filed, withdrawn",
    [
        ([("S-1", "2024-09-30"), ("RW", "2025-10-03")], "2026-06-12", None),
        ([("RW", "2026-05-01")], "2026-06-12", None),
        ([("S-1", "2026-05-01")], "2026-05-01", None),
        ([("S-1", "2025-06-12")], "2025-06-12", None),
        ([("S-1", "2025-06-11")], "2026-06-12", None),
    ],
)
def test_the_filing_day_is_the_first_of_the_newest_try(
    sec, tmp_path, lines, filed, withdrawn
):
    for form, day in [*lines, ("S-1", "2026-06-12"), ("S-1/A", "2026-06-15")]:
        sec.filed(1, "OpenAI", form, day)
    night(sec, tmp_path)
    found = company(tmp_path, 1)
    assert (found["filed"], found["withdrawn"]) == (filed, withdrawn)
    assert found["newest"] == "2026-06-15"
    night(sec, tmp_path)
    assert company(tmp_path, 1) == found


def test_the_first_report_after_the_prospectus_is_noted(sec, tmp_path):
    sec.ipo(1, day="2026-06-09", text=FINAL.replace("June 11", "June 8"))
    night(sec, tmp_path)
    assert company(tmp_path, 1)["first_report"] is None
    sec.filed(1, "Example Robotics, Inc.", "10-Q", "2026-06-15")
    sec.filed(1, "Example Robotics, Inc.", "10-K", "2026-06-12")
    sec.filed(1, "Example Robotics, Inc.", "10-Q", "2026-06-05")
    night(sec, tmp_path)
    assert company(tmp_path, 1)["first_report"] == {
        "form": "10-K",
        "filed": "2026-06-12",
    }
    assert sec.asked == []
    # One that enters the list late, and one on the price day itself.
    sec.filed(1, "Example Robotics, Inc.", "10-Q", "2026-06-11")
    sec.filed(1, "Example Robotics, Inc.", "20-F", "2026-06-08")
    night(sec, tmp_path)
    assert company(tmp_path, 1)["first_report"]["filed"] == "2026-06-11"


def test_a_named_company_keeps_its_place_without_a_ticker(sec, tmp_path):
    sec.ipo(1, name="OpenAI", day="2026-05-01", text=404)
    sec.pages[1]["tickers"], sec.pages[1]["exchanges"] = [], []
    assert night(sec, tmp_path)["followed"] == 1
    assert state(tmp_path)["left"] == {}


def test_a_withdrawal_on_the_day_of_the_registration(sec, tmp_path):
    sec.filed(1, "OpenAI", "S-1", "2026-06-01")
    sec.filed(1, "OpenAI", "RW", "2026-06-01")
    night(sec, tmp_path)
    assert company(tmp_path, 1)["withdrawn"] == "2026-06-01"


def test_a_renamed_company_stays_one_company(sec, tmp_path):
    sec.ipo(1)
    night(sec, tmp_path)
    sec.filed(1, "OpenAI Robotics", "10-Q", "2026-06-15")
    night(sec, tmp_path)
    found = company(tmp_path, 1)
    assert found["name"] == "OpenAI Robotics" and found["named"]
    assert list(state(tmp_path)["companies"]) == ["1"]


def test_one_failure_does_not_stop_the_others(sec, tmp_path):
    sec.ipo(1)
    sec.ipo(2)
    sec.down = {1}
    report = night(sec, tmp_path)
    assert report["followed"] == 1
    assert report["problems"] == [] and report["waiting"] == 1
    assert "secret" not in json.dumps(report)
    assert state(tmp_path)["left"] == {}

    # Long after the ten days of looking back.
    sec.down = set()
    sec.filed(999, "Daily Filer", "8-K", "2026-07-30")
    later = NOW + timedelta(days=45)
    state_now = state(tmp_path) | {"through": "2026-07-29"}
    (tmp_path / listings.STATE).write_text(json.dumps(state_now), encoding="utf8")
    report = night(sec, tmp_path, now=later)
    assert report["followed"] == 2 and state(tmp_path)["retry"] == {}


def test_five_failures_in_a_row_stop_the_run(sec, tmp_path):
    for cik in range(1, 8):
        sec.ipo(cik)
    sec.down = {2, 3, 4, 5, 6}
    report = night(sec, tmp_path)
    assert sec.asked == [1, 2, 3, 4, 5, 6]
    assert report["followed"] == 1
    assert report["problems"] == ["stopped after 5 failures in a row (1)"]
    assert report["waiting"] == 6
    assert sorted(state(tmp_path)["retry"]) == ["2", "3", "4", "5", "6", "7"]
    # The broken ones now come after nothing else, and each is asked for again.
    sec.down = set()
    assert night(sec, tmp_path)["followed"] == 7


def test_a_success_starts_the_count_of_failures_again(sec, tmp_path):
    for cik in range(1, 8):
        sec.ipo(cik)
    sec.down = {1, 2, 3, 4, 6}
    report = night(sec, tmp_path)
    assert report["problems"] == [] and report["waiting"] == 5
    assert sec.asked == [1, 2, 3, 4, 5, 6, 7]


def test_companies_that_failed_before_go_last(sec, tmp_path):
    for cik in range(1, 6):
        sec.ipo(cik)
    sec.down = {1, 2, 3, 4, 5}
    night(sec, tmp_path)
    sec.ipo(9)
    assert night(sec, tmp_path)["followed"] == 1
    assert sec.asked[0] == 9


def test_an_interrupted_run_keeps_what_was_done(sec, tmp_path):
    sec.ipo(1)
    sec.ipo(2)

    def stop(url):
        if "/data/2/" in url:
            raise KeyboardInterrupt
        return FINAL

    sec.document = stop
    with pytest.raises(KeyboardInterrupt):
        night(sec, tmp_path)
    saved = state(tmp_path)
    assert list(saved["companies"]) == ["1"] and saved["through"] is None
    del sec.document
    sec.texts[2] = FINAL
    assert night(sec, tmp_path)["followed"] == 2
    assert sec.asked == [2]


def test_the_first_night_looks_back_400_days_and_later_ones_10(sec, tmp_path):
    night(sec, tmp_path)
    assert sec.quarters == [(2025, 2), (2025, 3), (2025, 4), (2026, 1), (2026, 2)]
    sec.ipo(1, day="2026-06-05")
    sec.ipo(2, day="2026-06-04")
    night(sec, tmp_path)
    assert list(state(tmp_path)["companies"]) == ["1"]


def test_a_new_quarter_without_an_index_is_no_failure(sec, tmp_path):
    sec.closed = {(2026, 3): 403}
    now = datetime(2026, 7, 1, 12, tzinfo=UTC)
    sec.filed(999, "Daily Filer", "8-K", "2026-06-30")
    assert night(sec, tmp_path, now=now)["problems"] == []
    sec.closed = {(2026, 2): 403}
    report = night(sec, tmp_path, now=now)
    assert report["problems"] == ["the SEC's list: HTTPError (1)"]
    assert report["through"] == "2026-06-30"


def test_the_only_quarter_without_an_index_is_a_failure(sec, tmp_path):
    night(sec, tmp_path)
    sec.closed = {(2026, 2): 403}
    assert night(sec, tmp_path)["problems"] == ["the SEC's list: HTTPError (1)"]


@pytest.mark.parametrize("days, problems", [(5, 0), (6, 1)])
def test_an_old_list_is_a_problem(sec, tmp_path, days, problems):
    now = datetime(2026, 6, 15, 12, tzinfo=UTC) + timedelta(days=days)
    assert len(night(sec, tmp_path, now=now)["problems"]) == problems


def test_lines_from_after_today_are_not_read(sec, tmp_path):
    sec.ipo(1, day="2026-06-17")
    assert night(sec, tmp_path)["followed"] == 0


def test_an_amendment_restarts_the_two_years(sec, tmp_path):
    sec.filed(1, "OpenAI", "S-1", "2026-06-01")
    night(sec, tmp_path)
    sec.filed(1, "OpenAI", "S-1/A", "2026-06-15")
    night(sec, tmp_path)
    assert company(tmp_path, 1)["newest"] == "2026-06-15"


@pytest.mark.parametrize(
    "lines, filed, withdrawn",
    [
        ([("S-1", "2026-06-01"), ("RW", "2026-06-01")], "2026-06-01", "2026-06-01"),
        (
            [("S-1", "2026-01-01"), ("RW", "2026-02-01"), ("S-1/A", "2026-03-01")],
            "2026-01-01",
            None,
        ),
        (
            [
                ("S-1", "2025-01-01"),
                ("RW", "2025-02-01"),
                ("S-1", "2026-01-01"),
                ("RW", "2026-02-01"),
            ],
            "2026-01-01",
            "2026-02-01",
        ),
    ],
)
def test_the_company_page_says_which_try_is_current(lines, filed, withdrawn):
    page = {
        "name": "A",
        "filings": filings(*[(*x, f"a{i}") for i, x in enumerate(lines)]),
    }
    found = listings._new(1, page, [])
    assert (found["filed"], found["withdrawn"]) == (filed, withdrawn)
    assert found["newest"] == max(day for form, day in lines if form != "RW")


def test_a_withdrawal_from_before_the_filing_does_not_count(sec, tmp_path):
    sec.filed(1, "OpenAI", "RW", "2026-05-01")
    sec.filed(1, "OpenAI", "S-1/A", "2026-06-15")
    for key, value in zip(
        ("form", "filingDate", "accessionNumber", "primaryDocument"),
        ("S-1", "2026-06-12", "a", "a.htm"),
        strict=True,
    ):
        sec.pages[1]["filings"]["recent"][key].append(value)
    night(sec, tmp_path)
    assert company(tmp_path, 1)["withdrawn"] is None


def test_old_entries_leave_the_file(tmp_path, sec):
    entry = {"name": "A", "named": True, "priced": None, "newest": "2024-06-16"}
    entry |= {"filed": "2023-01-01"}
    entry |= {"ticker": None, "price": None, "lockup_days": None, "withdrawn": None}
    gone = entry | {"name": "B", "newest": "2024-06-15"}
    sold = entry | {"name": "C", "newest": "2023-01-01", "priced": "2024-06-16"}
    sold |= {"ticker": "C", "first_report": None}
    saved = {
        "through": "2026-06-15",
        "companies": {"1": entry, "2": gone, "3": sold},
        "left": {"a": ["fund", "2026-04-16"], "b": ["fund", "2026-04-15"]},
    }
    (tmp_path / listings.STATE).write_text(json.dumps(saved), encoding="utf8")
    night(sec, tmp_path)
    assert sorted(state(tmp_path)["companies"]) == ["1", "3"]
    assert list(state(tmp_path)["left"]) == ["a"]
