"""Small buyback offers, from invented pages to a closed paper trade."""

import json
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
import requests
from trading_days import window

from archer.events import earnings, offers
from archer.events.edgar import NEW_YORK, Edgar
from archer.events.files import read_rows
from archer.forecasts import offers as nightly
from archer.sessions import market_hours

DAYS = window(date(2027, 6, 30), 200)

ODD = (
    "If you own fewer than 100 Shares and tender all of them, we will buy your "
    "Shares first, without proration."
)
EXPIRES = (
    "The Offer will expire at 5:00 P.M., New York City time, on March 30, 2027, "
    "unless we extend it."
)
FIXED = "The price is $11.00 per Share, net to the seller in cash."
COVER = "Offer to Purchase for Cash Up to 1,000,000 Shares of its Common Stock."


def page(*parts, cover=COVER, odd=ODD, expires=EXPIRES):
    body = "".join(f"<p>{part}</p>" for part in (cover, *parts, odd, expires))
    return f"<html><body>{body}</body></html>"


def read(*parts, **kwargs):
    return offers.terms(offers.plain_text(page(*parts, **kwargs)))


RANGE = [
    "AT A PURCHASE PRICE NOT GREATER THAN $41.00 NOR LESS THAN $36.00 PER SHARE",
    "We will buy at a price not less than $36.00 and not more than $41.00 per share.",
    "The price will not be less than $ 36.00 per Share nor greater than $ 41.00 "
    "per Share.",
    "We invite you to tender at a price per share of not less than US$36.00 and not "
    "in excess of US$41.00 per Subordinate Voting Share.",
    "We will pay a purchase price between $36.00 and $41.00 per share.",
    "Shares are bought at prices not in excess of $41.00 nor less than $36.00 per "
    "Share.",
    # The total stands next to the range.
    "We offer to buy up to $200 million of our shares at a price not greater than "
    "$41.00 nor less than $36.00 per Share.",
]


@pytest.mark.parametrize("sentence", RANGE)
def test_price_range_in_several_wordings(sentence):
    found = read(sentence)
    assert (found.low, found.high) == (36.0, 41.0)
    assert found.expires == date(2027, 3, 30) and found.complete
    assert not found.restricted and set(found.quotes) == {
        "odd_lot",
        "price",
        "expires",
    }


@pytest.mark.parametrize(
    "sentence",
    [
        "The price is $2.50 per Share, net to the seller in cash, without interest.",
        "We are offering to purchase up to 500,000 shares at $2.50 per share.",
        "The Company offers to buy its shares for a purchase price of $2.50 per Share "
        "in cash.",
        "We will pay a purchase price of $2.50 per share, payable in cash.",
        "For up to 1,000,000 Shares At a Purchase Price of $2.50 Per Share",
        "The offer is for up to $15 million of its shares, $0.001 par value, at a "
        "fixed price of $2.50 per share.",
    ],
)
def test_fixed_price(sentence):
    found = read(sentence)
    assert (found.low, found.high) == (2.5, 2.5)


@pytest.mark.parametrize(
    "sentence",
    [
        "The Offer expires at 12:00 midnight, New York City time, at the end of the "
        "day on March 30, 2027.",
        "THE OFFER WILL EXPIRE ONE MINUTE AFTER 11:59 P.M., NEW YORK CITY TIME, ON "
        "TUESDAY, MARCH 30, 2027.",
        "The offer will expire on March 30, 2027, at 5:00 p.m., New York City time.",
    ],
)
def test_expiry_wordings(sentence):
    assert read(FIXED, expires=sentence).expires == date(2027, 3, 30)


@pytest.mark.parametrize(
    "parts",
    [
        # Two dates.
        [FIXED, "The Offer will expire at 5 pm, noon, New York time, on May 4, 2027."]
        + ["The offer expires at 5:00 p.m., New York City time, on May 4, 2027."],
        # A blank in a draft.
        [FIXED, ""],
    ],
)
def test_unsure_date_is_left_empty(parts):
    expires = EXPIRES if parts[1] else "It will expire at 5:00 p.m. New York time."
    found = read(*parts, expires=expires)
    assert found.expires is None and found.low == 11.0 and not found.complete


@pytest.mark.parametrize(
    "parts",
    [
        [FIXED, "The price is $12.00 per Share, net to the seller in cash."],
        [RANGE[1], "It is $50.00 per share, net to the seller in cash."],
        [RANGE[1], "Not less than $35.00 nor more than $41.00 per share."],
        # A Dutch auction whose range is not understood must not become the example.
        ["This modified Dutch auction has a floor of $36.00.", FIXED],
        ["The price is C$11.00 per Share, net to the seller in cash."],
        ["All amounts are in Canadian dollars.", FIXED],
        ["The aggregate price is not more than $50 million and not less than $9."],
        ["Not less than $12.00 nor greater than $11.00 per Share."],
        ["Not less than $0.00 nor greater than $11.00 per Share."],
    ],
)
def test_unsure_price_is_left_empty(parts):
    found = read(*parts)
    assert found.low is None and found.high is None and not found.complete
    assert found.expires == date(2027, 3, 30)


@pytest.mark.parametrize(
    "sentence",
    [
        "In May we issued shares to a lender at a price of $3.10 per share.",
        "Before the offer, a holder exchanged shares, implying a price of $3.10 per "
        "share, at an offer price of $3.10 per share.",
        "The merger agreement and the offer value the company at a price of $3.10 "
        "per share.",
        "The shares closed at a price of $3.10 per share.",
    ],
)
def test_the_price_of_another_deal_is_not_the_offer(sentence):
    assert read(sentence).low is None
    found = read(sentence, "The offer is at a fixed price of $2.50 per share.")
    assert (found.low, found.high) == (2.5, 2.5)


def test_the_withdrawal_deadline_is_not_a_second_expiry():
    later = (
        "You may withdraw Shares before the Offer expires and, unless accepted, after "
        "12:00 midnight, New York City time, on April 27, 2027."
    )
    assert read(FIXED, later).expires == date(2027, 3, 30)


def test_history_and_examples_do_not_change_the_price():
    history = "We completed an offer at $3.00 per share, net to the seller in cash."
    example = "If the price is $38.00 per Share, net to the seller in cash, you sell."
    assert read(FIXED, history).low == 11.0
    assert read(RANGE[0], example).high == 41.0


@pytest.mark.parametrize(
    "odd",
    [
        "Holders of fewer than 100 Shares may tender only if they owned them as of the "
        "close of business on February 1, 2027, and will be bought first.",
        "Odd lots receive priority, but only for holders since February 1, 2027.",
        # The list is cut at its semicolon.
        "We buy odd lots first from holders who tender all their Shares; and who owned "
        "them as of the close of business on February 1, 2027.",
        "Odd lots have priority if owned at 5:00 p.m., New York City time, on "
        "February 1, 2027.",
    ],
)
def test_record_date(odd):
    found = read(FIXED, odd=odd)
    assert found.record_date == date(2027, 2, 1) and found.restricted


def test_the_expiry_named_as_a_holding_date_is_no_record_date():
    odd = "Odd lots have priority if still owned as of March 30, 2027."
    assert not read(FIXED, odd=odd).restricted


def test_only_splits_after_the_filing_day_are_undone():
    prices = frame(DAYS[-20:], splits={str(DAYS[-10]): 0.1})
    assert offers.splits(prices, DAYS[-11]) == 0.1
    assert offers.splits(prices, DAYS[-10]) == 1
    assert offers.splits(prices, DAYS[-11], DAYS[-10]) == 0.1
    assert offers.splits(prices, DAYS[-11], DAYS[-11]) == 1


def test_unnamed_record_date_restricts_and_the_deadline_does_not():
    named = read(
        FIXED, odd=ODD + " Odd lot priority needs shares held on the Record Date."
    )
    unnamed = read(
        FIXED,
        odd="Odd lots have priority if owned as of the announcement date.",
    )
    assert unnamed.record_unread and unnamed.restricted and unnamed.record_date is None
    for when in ("as of the commencement of the Offer", "prior to the announcement"):
        assert read(FIXED, odd=f"Odd lots have priority if owned {when}.").restricted
    assert named.record_unread
    deadline = (
        "Odd lots are bought first if tendered by 5:00 p.m., New York City time, on "
        "March 30, 2027, and owned as of the close of business on the Expiration Date."
    )
    assert not read(FIXED, odd=deadline).restricted


@pytest.mark.parametrize(
    "odd",
    [
        "Holders of fewer than 100 Shares will not receive any preference.",
        "There is no odd lot priority in this Offer.",
        "Odd lots will be subject to proration like all other shares, first come.",
        "We will not give priority to holders of fewer than 100 Shares.",
        "Odd lots will not be purchased before proration.",
        "We have 100 shares.",
    ],
)
def test_no_odd_lot_rule(odd):
    assert read(FIXED, odd=odd) is None


def test_a_limit_on_who_gets_the_preference_keeps_the_rule():
    odd = ODD + " This odd lot preference is not available to holders of 100 or more."
    assert read(FIXED, odd=odd).low == 11.0


@pytest.mark.parametrize(
    "cover",
    [
        "Offer to Purchase for Cash Options to purchase shares of Common Stock.",
        "Offer to Purchase for Cash Warrants to buy Common Stock.",
        "Offer to Purchase for Cash up to 5,000 shares of Preferred Stock. Our common "
        "stock is not sought.",
        "Offer to Purchase for Cash all 5% Notes, convertible into common stock.",
        "Offer to Exchange shares of Common Stock for cash and new shares.",
        "Offer to Purchase for Cash units of a partnership.",
    ],
)
def test_other_offers_are_left_out(cover):
    assert read(FIXED, cover=cover) is None


def test_net_asset_value_funds_are_left_out():
    fund = "Shares are bought at a price equal to the net asset value per Share."
    assert read(FIXED, fund) is None
    assert read(FIXED, "The price is below our net asset value per share.")


PAID = (
    "The Offer expired at 5:00 p.m., New York City time, on March 30, 2027. The "
    "Company has accepted for purchase 900,000 Shares at a price of $11.50 per Share."
)


def test_endings():
    paid = offers.ending(PAID)
    assert (paid.kind, paid.price) == ("paid", 11.5) and "11.50" in paid.quote
    final = "Final results: the Offer expired. The purchase price of $11.50 per share."
    assert offers.ending(final).price == 11.5
    counted = (
        "The offer expired on March 30, 2027. The Company accepted 900,000 shares of "
        "Class A common stock for purchase at the purchase price of $11.50 per share."
    )
    assert offers.ending(counted).price == 11.5
    for word in ("has", "had"):
        gone = f"On March 3, 2027, the Company {word} terminated the tender offer."
        assert offers.ending(gone).kind == "withdrawn"
    assert offers.ending("The Offer has been withdrawn.").kind == "withdrawn"
    for sentence in (
        "The Company has extended the Offer to 5:00 p.m., New York City time, on "
        "April 13, 2027.",
        "This amendment is filed to extend the expiration date from March 30, 2027 "
        "to April 13, 2027.",
        "The Offer is being extended. The Offer will now expire at 5:00 p.m., New "
        "York City time, on April 13, 2027, unless further extended.",
    ):
        found = offers.ending(sentence)
        assert (found.kind, found.expires) == ("extended", date(2027, 4, 13))


@pytest.mark.parametrize(
    "note",
    [
        "Calculated solely to determine the filing fee, for 1,000,000 shares accepted "
        "for purchase at $10.25 per share in cash.",
        "The amount is based on the purchase of 1,000,000 shares at the minimum "
        "tender offer price of $10.25 per share.",
    ],
)
def test_the_note_on_the_filing_fee_names_no_price_paid(note):
    assert offers.ending(f"{note} The offer expired. Final results follow.") is None
    assert offers.ending(f"{note} {PAID}").price == 11.5


def test_a_promise_to_pay_does_not_hide_the_price():
    text = PAID.replace("per Share.", "per Share and will pay promptly.")
    assert offers.ending(text).price == 11.5


@pytest.mark.parametrize(
    "text",
    [
        "The Offer expired. Final results will be announced. The price of $11.50 per "
        "share applies.",
        "The Offer expired. Shares are to be accepted for purchase at $11.50 per share.",
    ],
)
def test_no_ending_is_guessed_from_a_promise(text):
    assert offers.ending(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "The Offer will expire on March 30, 2027, unless the Offer is extended.",
        "We may terminate the Offer. If the Offer has been terminated, we return.",
        "We have the right to extend the Offer past March 30, 2027.",
        "Shares tendered and not withdrawn from the offer by April 1, 2027.",
        "Preliminary results: the Offer expired. We have accepted for purchase shares "
        "at $11.50 per share.",
        "The Offer expired. We expect to accept shares at a price of $11.50 per share.",
        "The Offer expired. We have accepted for payment the Shares. The price of "
        "$11.50 per share or a price of $12.00 per share.",
        "The Offer has not expired yet. A price of $11.50 per share applies.",
    ],
)
def test_no_ending_is_guessed(text):
    assert offers.ending(text) is None


def test_the_forced_sale_is_ten_sessions_after_the_expiry():
    expires = date(2027, 3, 26)  # Good Friday, not a session.
    sell = offers.nth_after(expires, 10)
    assert sell == date(2027, 4, 9)
    paid = {"accession": "a", "kind": "paid", "price": 11.0, "expires": None}
    late = offers.follow(expires, 11.0, [paid | {"filed": str(sell)}])
    assert late == ("end not found", sell, None, expires)
    early = offers.follow(expires, 11.0, [paid | {"filed": "2027-04-08"}])
    assert early == ("paid", date(2027, 4, 8), 11.0, expires)
    # Nobody is paid before the offer has expired.
    assert offers.follow(expires, 11.0, [paid | {"filed": "2027-03-25"}]).how != "paid"
    # A price above the offer's top is not believed.
    assert offers.follow(expires, 10.0, [paid | {"filed": "2027-04-08"}]).how != "paid"
    moved = {"accession": "b", "kind": "extended", "price": None, "filed": "2027-03-25"}
    rows = [paid | {"filed": "2027-04-14"}, moved | {"expires": "2027-04-13"}]
    assert offers.follow(expires, 11.0, rows).how == "paid"
    gone = {"accession": "c", "kind": "withdrawn", "filed": "2027-03-12"}
    assert offers.follow(expires, 11.0, [gone]).session == date(2027, 3, 15)


def test_gap_and_costs_by_hand():
    assert offers.worth(10.1, 10.0) and not offers.worth(10.09, 10.0)
    # 99 x 11.50 - 99 x 10.20 - 1 - 1 - 25.
    assert offers.profit(10.2, 99 * 11.5) == pytest.approx(101.70)
    assert offers.profit(10.2, 99 * 11.5, fee=0) == pytest.approx(126.70)


def test_an_extension_of_years_belongs_to_another_contract():
    expires = date(2027, 3, 30)
    loan = {"accession": "a", "filed": "2027-03-10", "kind": "extended", "price": None}
    for moved, kept in (("2027-07-28", "2027-07-28"), ("2027-07-29", "2027-03-30")):
        found = offers.follow(expires, 11.0, [loan | {"expires": moved, "ranges": []}])
        assert str(found.expires) == kept


def test_a_raised_range_may_pay_up_to_its_new_top():
    raised = {"accession": "a", "filed": "2027-03-10", "kind": None, "price": None}
    raised |= {"expires": None, "ranges": [[11.0, 12.0], [13.0, 14.0]]}
    paid = {"accession": "b", "filed": "2027-04-01", "kind": "paid", "price": 13.5}
    paid |= {"expires": None, "ranges": []}
    expires = date(2027, 3, 30)
    assert offers.follow(expires, 12.0, [raised, paid]).price == 13.5
    assert offers.follow(expires, 12.0, [paid]).how == "end not found"
    assert offers.repriced(11.0, 12.0, [raised])
    assert not offers.repriced(11.0, 12.0, [raised | {"ranges": [[11.0, 12.0]]}, paid])


def test_verdict_limits():
    base = {"offers": 15, "low_usd": 0.01, "high_usd": 10.0, "with_a_profit": 0.75}
    assert offers.verdict(base) == "pass"
    for change in ({"offers": 14}, {"low_usd": 0.0}, {"with_a_profit": 0.74}):
        assert offers.verdict(base | change) == "inconclusive"
    assert offers.verdict(base | {"high_usd": 9.99}) == "fail"
    # One losing offer has a range without any width, and still proves nothing.
    assert offers.verdict(base | {"high_usd": -5.0, "offers": 14}) == "inconclusive"
    assert offers.verdict({"offers": 0}) == "inconclusive"
    found = offers.summary([10.0, -5.0, 40.0])
    assert found["mean_usd"] == 15.0 and found["with_a_profit"] == 0.667
    assert found["low_usd"] == -5.0 and found["high_usd"] == 40.0


class Sec:
    """A small SEC: an index, filing headers and pages."""

    def __init__(self):
        self.filings, self.pages, self.broken, self.asked = [], {}, set(), []

    def add(self, accession, filed, form="SC TO-I", cik=1, **documents):
        """documents maps an attachment type, with _ for dots, to its page."""
        self.filings.append((cik, form, filed, accession))
        parts = [(form, f"{accession}-main.htm", documents.pop("main", "<p>x</p>"))]
        parts += [
            (kind.replace("_", "."), f"{accession}-{i}.htm", text)
            for i, (kind, text) in enumerate(documents.items())
        ]
        listing = "".join(
            f"<TYPE>{kind}\n<SEQUENCE>1\n<FILENAME>{name}\n" for kind, name, _ in parts
        )
        self.pages[f"{accession}-index-headers.html"] = listing
        self.pages |= {name: text for _, name, text in parts}

    def get(self, url):
        name = url.rsplit("/", 1)[1]
        self.asked.append(name)
        if name in self.broken:
            raise requests.ConnectionError
        if name == "master.gz":
            year, quarter = url.split("/")[-3], int(url.split("/")[-2][-1])
            lines = [
                f"{cik}|N|{form}|{filed}|edgar/data/{cik}/{accession}.txt"
                for cik, form, filed, accession in self.filings
                if filed.startswith(year) and (int(filed[5:7]) + 2) // 3 == quarter
            ]
            content = "\n".join(lines).encode()
            return type("R", (), {"content": content})
        if name not in self.pages:
            response = type("R", (), {"status_code": 404})()
            raise requests.HTTPError(response=response)
        return type("R", (), {"text": self.pages[name]})

    def edgar(self):
        edgar = Edgar("A b@c.d")
        edgar._get = self.get
        edgar.listings = lambda: [
            {"cik": 1, "ticker": "ONE", "exchange": "NYSE"},
            {"cik": 2, "ticker": "TWO", "exchange": "Nasdaq"},
            {"cik": 3, "ticker": "OTCX", "exchange": "OTC"},
        ]
        return edgar


def test_offer_page_is_the_longest_offer_attachment():
    sec = Sec()
    sec.add(
        "a",
        "2027-03-01",
        **{"EX-99_(A)(1)(B)": "<p>short</p>", "EX-99_A1A": page(FIXED)},
        **{"EX-99_(A)(5)(A)": page(FIXED, FIXED, FIXED)},
    )
    sec.add("b", "2027-03-01", main="<p>main</p>")
    edgar = sec.edgar()
    row = {"cik": 1, "ticker": "ONE", "filed": "2027-03-01"}
    assert edgar.offer_page(offers.filing(row | {"accession": "a"})) == page(FIXED)
    assert edgar.offer_page(offers.filing(row | {"accession": "b"})) == "<p>main</p>"
    text = edgar.amendment_text(offers.filing(row | {"accession": "a"}))
    assert "price" in text and "short" not in text
    for kind in ("EX-99_(A)(7)", "EX-99_(A)(9)", "EX-99_(A)(12)", "EX-99_(A)(4)"):
        sec.add(kind, "2027-03-02", "SC TO-I/A", **{kind: "<p>news</p>"})
        found = edgar.amendment_text(offers.filing(row | {"accession": kind}))
        assert ("news" in found) == (kind != "EX-99_(A)(4)")


RANGE_PAGE = page("Not less than $11.00 nor more than $12.00 per share.")


def frame(sessions, prices=None, splits=None):
    """Flat prices of $10, with other opening and closing prices where given."""
    index = pd.DatetimeIndex(sessions)
    result = pd.DataFrame(
        {"Open": 10.0, "Close": 10.0, "Volume": 1e6, "Stock Splits": 0.0}, index=index
    )
    for day, (opened, closed) in (prices or {}).items():
        if pd.Timestamp(day) in index:
            result.loc[pd.Timestamp(day), ["Open", "Close"]] = opened, closed
    result["High"] = result[["Open", "Close"]].max(axis=1)
    result["Low"] = result[["Open", "Close"]].min(axis=1)
    result["Adj Close"] = result["Close"]
    for day, ratio in (splits or {}).items():
        if pd.Timestamp(day) in index:
            result.loc[pd.Timestamp(day), "Stock Splits"] = ratio
    return result


class Night:
    def __init__(self, root, monkeypatch):
        self.root, self.sec = root, Sec()
        self.prices, self.splits, self.gone = {}, {}, set()

        def feed(names, sessions):
            # Nothing after the decision may be asked for.
            assert market_hours(sessions[-1])[1] <= self.now
            return {
                n: frame(sessions, self.prices, self.splits)
                for n in names
                if n not in self.gone
            }

        monkeypatch.setattr(nightly, "download", feed)

    def __call__(self, day, hour=20):
        self.now = datetime(*map(int, day.split("-")), hour, tzinfo=NEW_YORK)
        return nightly.run(self.root, edgar=self.sec.edgar(), clock=lambda: self.now)

    def rows(self, kind):
        return [r for r in read_rows(self.root / "offers.jsonl") if r["kind"] == kind]


@pytest.fixture
def night(tmp_path, monkeypatch):
    return Night(tmp_path, monkeypatch)


def offer(night, accession="a", filed="2027-03-01", cik=1, document=RANGE_PAGE):
    night.sec.add(accession, filed, cik=cik, **{"EX-99_(A)(1)(A)": document})


def amend(night, accession, filed, text, cik=1):
    night.sec.add(accession, filed, "SC TO-I/A", cik=cik, main=f"<p>{text}</p>")


EXTENDED = (
    "The Company has extended the Offer to 5:00 p.m., New York City time, on "
    "April 13, 2027."
)


def test_seen_bought_extended_paid(night):
    offer(night)
    # Filed tomorrow, so it does not exist yet.
    offer(night, "later", "2027-03-02", cik=2)
    offer(night, "otc", cik=3)
    night.prices = {"2027-03-02": (10.2, 10.4)}
    first = night("2027-03-01")
    assert [r["accession"] for r in night.rows("seen")] == ["a", "otc"]
    (order,) = night.rows("order")
    assert (order["buy"], order["close"]) == ("2027-03-02", 10.0)
    assert not night.rows("bought")
    assert first["open"][0]["state"] == "to buy"
    assert first["open"][0]["expected_profit_usd"] == pytest.approx(99 - 27)
    before = night.root.joinpath("offers.jsonl").read_text()
    assert night("2027-03-01", 22) == first
    assert night.root.joinpath("offers.jsonl").read_text() == before

    night.sec.filings = [f for f in night.sec.filings if f[3] != "later"]
    night("2027-03-02")
    (bought,) = night.rows("bought")
    assert (bought["session"], bought["open"]) == ("2027-03-02", 10.2)

    amend(night, "b", "2027-03-29", EXTENDED)
    report = night("2027-03-29")
    assert report["open"][0]["expires"] == "2027-04-13"
    assert not night("2027-04-14")["closed"]
    amend(night, "c", "2027-04-15", PAID)
    report = night("2027-04-15")
    (closed,) = night.rows("closed")
    assert (closed["how"], closed["money"]) == ("paid", 1138.5)
    assert (closed["profit"], closed["profit_without_fee"]) == (101.7, 126.7)
    assert report["total_profit_usd"] == 101.7 and not report["open"]
    assert report["total_without_fee_usd"] == 126.7
    before = night.root.joinpath("offers.jsonl").read_text()
    night("2027-04-15", 23)
    assert night.root.joinpath("offers.jsonl").read_text() == before
    # No page was asked for twice.
    pages = [n for n in night.sec.asked if n != "master.gz"]
    assert len(pages) == len(set(pages))


def test_a_filing_that_enters_the_index_late_is_still_seen(night):
    night("2027-03-04")
    offer(night, filed="2027-03-01")
    night("2027-03-05")
    assert [r["accession"] for r in night.rows("seen")] == ["a"]


def test_no_order_once_the_market_has_opened(night):
    offer(night)
    assert not night("2027-03-02", 10)["open"] and not night.rows("order")
    night("2027-03-02")
    assert night.rows("order")[0]["buy"] == "2027-03-03"


def test_nothing_is_skipped_while_the_market_is_open(night):
    offer(night, document=RANGE_PAGE.replace("March 30", "March 4"))
    night("2027-03-02", 10)
    assert not night.rows("skip") and not night.rows("order")


def test_the_open_is_checked_again_just_before_writing(night, monkeypatch):
    offer(night)
    moments = [datetime(2027, 3, 1, 20, tzinfo=NEW_YORK)]
    original = nightly.worth

    def slow(low, price):
        moments[0] = datetime(2027, 3, 2, 9, 30, tzinfo=NEW_YORK)
        return original(low, price)

    monkeypatch.setattr(nightly, "worth", slow)
    night.now = moments[0]
    nightly.run(night.root, edgar=night.sec.edgar(), clock=lambda: moments[0])
    assert not night.rows("order")


def test_an_order_is_not_written_after_the_open(night, monkeypatch):
    offer(night)
    night.now = datetime(2027, 3, 1, 20, tzinfo=NEW_YORK)
    slow = [night.now]
    original = nightly.download

    def feed(names, sessions):
        slow[0] = datetime(2027, 3, 2, 9, 30, tzinfo=NEW_YORK)
        return original(names, sessions)

    monkeypatch.setattr(nightly, "download", feed)
    nightly.run(night.root, edgar=night.sec.edgar(), clock=lambda: slow[0])
    assert not night.rows("order")


@pytest.mark.parametrize(
    ("prices", "expiry", "reason"),
    [
        ({"2027-03-01": (10, 10.9)}, "March 30", "no gap at the last close"),
        ({}, "March 4", "expires too soon"),
    ],
)
def test_reasons_not_to_order(night, prices, expiry, reason):
    offer(night, document=RANGE_PAGE.replace("March 30", expiry))
    night.prices = prices
    night("2027-03-01")
    assert night.rows("skip")[0]["reason"] == reason and not night.rows("order")


def test_three_sessions_after_the_purchase_are_enough(night):
    offer(night, document=RANGE_PAGE.replace("March 30", "March 5"))
    night("2027-03-01")
    assert night.rows("order")


def test_opening_price_above_the_offer_is_too_late(night):
    offer(night)
    night("2027-03-01")
    night.prices = {"2027-03-02": (10.9, 10.9)}
    night("2027-03-02")
    assert night.rows("skip")[0]["reason"] == "too late"
    assert not night.rows("bought") and not night.rows("closed")


def test_withdrawn_offer_is_sold_at_the_next_open(night):
    offer(night)
    night("2027-03-01")
    night("2027-03-02")
    amend(night, "b", "2027-03-10", "The Company has terminated the tender offer.")
    night("2027-03-10")
    assert not night.rows("closed")
    night.prices = {"2027-03-11": (9.0, 9.5)}
    night("2027-03-11")
    (closed,) = night.rows("closed")
    assert (closed["how"], closed["session"]) == ("withdrawn", "2027-03-11")
    assert closed["profit"] == pytest.approx(99 * -1.0 - 27)


def test_withdrawn_before_the_purchase(night):
    offer(night)
    night("2027-03-01", 20)
    amend(night, "b", "2027-03-01", "The Company has terminated the tender offer.")
    night("2027-03-02")
    assert night.rows("skip")[0]["reason"] == "ended before the purchase"


def test_end_not_found_sells_at_the_tenth_open(night):
    offer(night)
    night("2027-03-01")
    night("2027-03-02")
    sell = offers.nth_after(date(2027, 3, 30), 10)
    night.prices = {str(sell): (10.5, 10.5)}
    night(str(sell - timedelta(days=1)))
    assert not night.rows("closed")
    night(str(sell))
    (closed,) = night.rows("closed")
    assert (closed["how"], closed["price"]) == ("end not found", 10.5)
    assert closed["profit"] == pytest.approx(99 * 0.5 - 27)


def test_an_unread_amendment_holds_the_trade_and_is_read_again(night):
    offer(night)
    night("2027-03-01")
    night("2027-03-02")
    amend(night, "b", "2027-04-01", PAID)
    night.sec.broken = {"b-main.htm"}
    sell = str(offers.nth_after(date(2027, 3, 30), 10))
    report = night(sell)
    assert report["problems"] and not night.rows("closed")
    assert night.rows("scan")[-1]["through"] == "2027-03-02"
    night.sec.broken = set()
    night(sell, 23)
    assert night.rows("closed")[0]["how"] == "paid"


def test_unreadable_filings_do_not_stop_the_nights(night):
    night.sec.add("pdf", "2027-03-01", cik=2)
    night.sec.pages["pdf-index-headers.html"] = "<TYPE>SC TO-I\n<FILENAME>a.pdf\n"
    offer(night)
    amend(night, "b", "2027-03-01", PAID)
    del night.sec.pages["b-index-headers.html"]
    report = night("2027-03-01")
    assert not report["problems"] and night.rows("order")
    assert "No readable document" in night.rows("seen")[1]["left_out"]
    assert night.rows("amendment")[0]["found"]["kind"] is None


def test_missing_prices_wait(night):
    offer(night)
    night.gone = {"ONE"}
    night("2027-03-01")
    assert not night.rows("order") and not night.rows("skip")
    night.gone = set()
    night("2027-03-02")
    night.gone = {"ONE"}
    night("2027-03-03")
    assert not night.rows("bought") and not night.rows("skip")
    night("2027-03-10")
    assert night.rows("skip")[0]["reason"] == "no opening price"


def test_a_record_date_means_no_paper_trade(night):
    late = (
        "Holders of fewer than 100 Shares as of the close of business on February 1, "
        "2027 are bought first."
    )
    offer(night, document=page(RANGE[1], odd=late))
    night("2027-03-01")
    assert night.rows("seen")[0]["left_out"] == "record date"
    assert not night.rows("order")


def test_a_changed_price_range_stops_the_purchase(night):
    offer(night)
    cut = "The price is now not less than $8.00 nor more than $9.00 per share."
    amend(night, "b", "2027-03-01", cut)
    night("2027-03-01")
    assert not night.rows("order")
    assert night.rows("skip")[0]["reason"] == "price changed, read it yourself"


def test_the_first_night_of_a_quarter_has_no_index_yet(night, monkeypatch):
    offer(night, filed="2027-03-31")
    real, tried = night.sec.get, []

    def get(url):
        if "2027/QTR2" in url:
            tried.append(url)
            raise requests.HTTPError(response=type("R", (), {"status_code": 403})())
        return real(url)

    monkeypatch.setattr(night.sec, "get", get)
    night("2027-04-01")
    assert tried and len(night.rows("seen")) == 1


def test_a_missing_last_close_leaves_the_night_unfinished(night):
    offer(night)
    night.gone = {"ONE"}
    assert night("2027-03-01")["problems"] == ["ONE: no price for 2027-03-01 yet"]
    night.gone = set()
    # The next try of the same night still writes the order in time.
    assert night("2027-03-01")["problems"] == [] and len(night.rows("order")) == 1


def test_offers_for_the_owner_and_first_look_back(night):
    offer(night, "read", "2027-01-20", document=page("Price to follow."))
    offer(night, "old", "2027-01-10")
    report = night("2027-03-01")
    assert [r["accession"] for r in night.rows("seen")] == ["read"]
    assert report["read_yourself"][0]["expires"] == "2027-03-30"
    assert not night.rows("order")
    assert not night("2027-03-31")["read_yourself"]


def test_a_split_after_the_purchase_changes_the_share_count(night):
    offer(night)
    night("2027-03-01")
    night("2027-03-02")
    night.splits = {"2027-03-08": 2.0}
    amend(night, "b", "2027-04-01", PAID.replace("11.50", "5.75"))
    night("2027-04-01")
    (closed,) = night.rows("closed")
    assert (closed["shares"], closed["money"]) == (198.0, 1138.5)


SESSIONS = window(date(2027, 6, 30), 150)


def study(tmp_path, monkeypatch, prices=None, splits=None, sec=None):
    if sec is None:
        sec = Sec()
        sec.add("a", "2027-03-01", **{"EX-99_(A)(1)(A)": RANGE_PAGE})
        sec.add("b", "2027-04-01", "SC TO-I/A", main=f"<p>{PAID}</p>")
    root = tmp_path / "study"
    offers.collect(sec.edgar(), root, today=date(2027, 6, 1))

    def feed(names, sessions):
        kept = [d for d in sessions if d >= SESSIONS[0]]
        return {n: frame(kept, prices, splits) for n in names}

    monkeypatch.setattr(earnings, "download", feed)
    (root / "through.txt").write_text("2027-06-01")
    offers.save_prices(root)
    return sec, root


# The index is read from 2015, one request per quarter.
def test_study_by_hand_and_after_a_reverse_split(tmp_path, monkeypatch):
    bought = {"2027-03-03": (10.2, 10.2)}
    sec, root = study(tmp_path, monkeypatch, bought)
    report = offers.measure(root)
    (line,) = report["offers"]
    assert (line["buy"], line["open"], line["end"]) == (
        "2027-03-03",
        10.2,
        "2027-04-01",
    )
    assert (line["money"], line["profit"]) == (1138.5, 101.7)
    assert report["profit"]["mean_usd"] == 101.7
    assert report["profit_without_fee"]["mean_usd"] == 126.7
    assert report["verdict"] == "inconclusive"
    asked = len(sec.asked)
    offers.collect(sec.edgar(), root)
    assert len(sec.asked) == asked

    # A 1-for-10 reverse split later makes Yahoo show ten times the old prices.
    shown = {d: (100.0, 100.0) for d in map(str, SESSIONS)}
    shown["2027-03-03"] = (102.0, 102.0)
    _, other = study(tmp_path / "split", monkeypatch, shown, {"2027-05-03": 0.1})
    (again,) = offers.measure(other)["offers"]
    assert again["open"] == pytest.approx(10.2) and again["profit"] == 101.7


@pytest.mark.parametrize(
    ("prices", "splits", "reason"),
    [
        ({"2027-03-03": (10.9, 10.9)}, None, "no gap at the open"),
        (None, {"2027-03-15": 2.0}, "split during the offer"),
    ],
)
def test_study_drops(tmp_path, monkeypatch, prices, splits, reason):
    _, root = study(tmp_path, monkeypatch, prices, splits)
    assert offers.measure(root)["dropped"] == {reason: 1}


def test_study_sells_at_the_open_without_an_end(tmp_path, monkeypatch):
    sec = Sec()
    sec.add("a", "2027-03-01", **{"EX-99_(A)(1)(A)": RANGE_PAGE})
    # A later offer of the same company owns the amendments after it.
    sec.add("z", "2027-03-31", **{"EX-99_(A)(1)(A)": "<p>options</p>"})
    sec.add("b", "2027-04-01", "SC TO-I/A", main=f"<p>{PAID}</p>")
    sell = str(offers.nth_after(date(2027, 3, 30), 10))
    _, root = study(tmp_path, monkeypatch, {sell: (9.0, 9.0)}, sec=sec)
    (line,) = offers.measure(root)["offers"]
    assert (line["how"], line["end"], line["price"]) == ("end not found", sell, 9.0)
    assert line["profit"] == pytest.approx(99 * -1.0 - 27)
    assert [r["accession"] for r in read_rows(root / "left.jsonl")] == ["z"]


GONE = "The Company has terminated the tender offer."


@pytest.mark.parametrize(
    ("filed", "dropped"),
    [("2027-03-02", {"ended before the purchase": 1}), ("2027-03-03", {})],
)
def test_study_knows_only_earlier_filings_at_the_purchase(
    tmp_path, monkeypatch, filed, dropped
):
    sec = Sec()
    sec.add("a", "2027-03-01", **{"EX-99_(A)(1)(A)": RANGE_PAGE})
    sec.add("b", filed, "SC TO-I/A", main=f"<p>{GONE}</p>")
    _, root = study(tmp_path, monkeypatch, sec=sec)
    assert offers.measure(root)["dropped"] == dropped


@pytest.mark.parametrize(
    ("expiry", "dropped"), [("March 5", {"expires too soon": 1}), ("March 8", {})]
)
def test_study_needs_three_sessions_after_the_purchase(
    tmp_path, monkeypatch, expiry, dropped
):
    sec = Sec()
    document = RANGE_PAGE.replace("March 30", expiry)
    sec.add("a", "2027-03-01", **{"EX-99_(A)(1)(A)": document})
    _, root = study(tmp_path, monkeypatch, sec=sec)
    assert offers.measure(root)["dropped"] == dropped


def test_collect_resumes_and_marks_a_missing_page(tmp_path):
    sec = Sec()
    sec.add("a", "2027-03-01", **{"EX-99_(A)(1)(A)": RANGE_PAGE})
    sec.add("n", "2027-03-02", cik=2)
    del sec.pages["n-index-headers.html"]
    sec.add("old", "2015-01-01")
    sec.broken = {"n.txt"}
    with pytest.raises(requests.ConnectionError):
        offers.collect(sec.edgar(), tmp_path, today=date(2027, 6, 1))
    sec.broken, sec.asked = set(), []
    report = offers.collect(sec.edgar(), tmp_path, today=date(2027, 6, 1))
    assert "a-0.htm" not in sec.asked
    assert report["offers_in_index"] == 2 and report["complete"] == 1
    (left,) = read_rows(tmp_path / "left.jsonl")
    assert left["left_out"] == "the SEC has no page for it"
    assert json.loads((tmp_path / "coverage.json").read_text()) == report
