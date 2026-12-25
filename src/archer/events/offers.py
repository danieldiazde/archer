"""Find small buyback offers, and check whether past ones paid a small holder.

In an issuer tender offer a company buys back its own shares, often above the market
price. Many offers buy holders of fewer than 100 shares (an odd lot) in full, before
anyone else. The plan was fixed in docs/studies/small-offers.md before any result
existed. Paper only. Nothing here places an order.
"""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal, NamedTuple

import numpy as np
import pandas as pd
import requests

from ..sessions import advance, market_hours
from ..strategy import _Contract
from . import earnings
from .earnings import frozen_sessions, usable
from .edgar import ARCHIVES, Edgar, Filing, index_rows, on_exchange, plain_text
from .files import append_row, read_rows

OFFER, AMENDMENT = "SC TO-I", "SC TO-I/A"
FIRST_DAY = date(2015, 1, 2)
# One share under an odd lot.
SHARES = 99
TRADE_USD = 1.0
# Many brokers charge for taking part in an offer.
HANDLING_FEE_USD = 25.0
# The lowest offer price must be this far above the price paid.
GAP = 0.01
# Time for the purchase to settle and for the shares to be offered to the company.
MIN_SESSIONS = 3
END_SESSIONS = 10
LONGEST_EXTENSION = timedelta(days=120)
MIN_OFFERS = 15
MIN_WINNERS = 0.75
SMALL_PROFIT_USD = 10.0
DRAWS = 5000

_MONTH = (
    "(?:January|February|March|April|May|June|July|August|September|October|"
    "November|December)"
)
_DATE = rf"{_MONTH} \d{{1,2}}, ?\d{{4}}"
_DAY = r"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,? )?"
_PRICE = r"[A-Za-z]{0,3}\$\d[\d,]*(?:\.\d+)?"
_PER = r"per (?:[\w-]+ ){0,4}?shares?\b"
_JOIN = r"(?:,? " + _PER + r")?[^$.;]{0,60}?\b(?:nor|and|or|but)\b (?:not |no )?"
_HIGH_FIRST = (
    rf"\b(?:not|no) (?:be )?(?:greater|more|higher|in excess) (?:than|of) ({_PRICE}){_JOIN}"
    rf"(?:less|lower) than ({_PRICE})"
)
_LOW_FIRST = (
    rf"\b(?:not|no) (?:be )?(?:less|lower) than ({_PRICE}){_JOIN}"
    rf"(?:(?:greater|more|higher) than|in excess of) ({_PRICE})"
)
_BETWEEN = (
    r"(?:purchase price|offer price|at a (?:single )?price(?: per share)?|"
    r"tender (?:your |their )?shares at (?:a )?prices?)[^$.;]{0,40}?\bbetween "
    rf"({_PRICE})(?:,? {_PER})? and ({_PRICE})"
)
_FIXED = (
    rf"({_PRICE}) (?:in cash )?{_PER}[^$.;]{{0,30}}?\bnet to (?:the )?"
    r"(?:seller|sellers|tendering|holder|you)\b",
    r"offer(?:ing|s)? to (?:purchase|buy|repurchase)\b[^$;]{0,250}?\b(?:at|for)"
    rf"(?: a (?:purchase |cash )?price of)? ({_PRICE}) (?:in cash )?{_PER}",
    rf"purchase price of ({_PRICE}) {_PER}[^$.;]{{0,40}}?\bcash\b",
)
# The plainest wording can also describe an old sale or another deal.
_PLAIN = (
    r"\bat an? (?:(?:fixed|cash|single|purchase|offer|tender) ){0,3}price of "
    rf"({_PRICE}) (?:in cash )?{_PER}"
)
_OTHER_DEAL = (
    r"\bissued (?:to|at|for|in)\b|private placement|\bexercis|\bconver[ts]|\bimplying\b|"
    r"\baverage\b|\bagreement\b|\bmerger\b"
)
_PAST = r"\b(?:completed|expired|repurchased|sold|acquired|previously|we purchased)\b"
_ODD = (
    r"\bodd[- ]lots?\b|(?:fewer|less) than (?:100|one hundred(?: \(100\))?) "
    r"(?:[\w-]+ ){0,3}?shares|\b99 (?:or fewer|or less) shares|"
    r"\b99 shares or (?:fewer|less)"
)
_FIRST = (
    r"before (?:any )?pro-?ration|without (?:any )?pro-?ration|"
    r"not (?:be )?(?:subject to (?:any )?pro-?ration|prorated)|"
    r"\bpriority\b|\bpreference\b|\bpreferential\b|\bfirst\b"
)
_NO_RULE = (
    r"\bno (?:odd[- ]lot )?(?:preference|priority|preferential)",
    r"\bno odd[- ]lot\b",
    r"\b(?:will|shall|do|does) not (?:be )?(?:receiv|giv|afford|grant|accord|provid|"
    r"offer|have|entitled)\w*\b[^.;]{0,40}?\b(?:preference|priority|preferential)",
    r"(?:preference|priority)[^.;]{0,30}?\bwill not be (?:given|afforded|granted|"
    r"offered)",
    r"\bwill not be (?:accepted|purchased) before pro-?ration",
    r"(?:odd[- ]lots?(?: holders?)?|fewer than 100 shares)[^.;,]{0,40}?\b"
    r"(?:will|shall) (?:also )?be (?:subject to pro-?ration|prorated)",
)
_NAV = (
    r"(?:equal to|price of|\bat|\bfor) (?:\d+(?:\.\d+)?% of )?(?:the |its |our |such )?"
    r"(?:(?:most recent(?:ly)?|then[- ]current|current|estimated|determined|"
    r"calculated) ){0,3}net asset value"
)


class Terms(_Contract):
    """What an offer says. A missing value could not be read with certainty."""

    low: float | None = None
    high: float | None = None
    expires: date | None = None
    record_date: date | None = None
    # The offer names an earlier date for holders, but not which day it is.
    record_unread: bool = False
    quotes: dict[str, str]

    @property
    def complete(self) -> bool:
        return None not in (self.low, self.high, self.expires)

    @property
    def restricted(self) -> bool:
        return self.record_date is not None or self.record_unread


class Ending(_Contract):
    kind: Literal["paid", "withdrawn", "extended"]
    price: float | None = None
    expires: date | None = None
    quote: str


class End(NamedTuple):
    """How a trade ends: the way, the day money comes, the price and the last expiry."""

    how: str
    session: date
    price: float | None
    expires: date


def _flat(text: str) -> str:
    text = " ".join(text.split())
    text = re.sub("[\u2010-\u2015]", "-", text)
    text = re.sub(r"\$\s+", "$", text)
    text = re.sub(r" ([,.;:])", r"\1", text)
    # These full stops would otherwise look like the end of a sentence.
    text = re.sub(r"(?i)\b([ap])\.\s?m\.", r"\1m", text)
    text = re.sub(r"\bU\.\s?S\.", "US", text)
    return re.sub(r"\b(Inc|Corp|Co|Ltd|No|Mr|Ms|Dr|St)\.", r"\1", text)


def _sentences(flat: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;]) +", flat) if s]


def _quote(sentence: str, at: int = 0) -> str:
    start = 0 if len(sentence) <= 300 else max(0, min(at - 100, len(sentence) - 300))
    return sentence[start : start + 300]


def _day(words: str) -> date | None:
    words = re.sub(r", ?", ", ", words).title()
    try:
        return datetime.strptime(words, "%B %d, %Y").date()
    except ValueError:
        return None


def _money(words: str) -> float | None:
    currency, number = words.split("$")
    if currency.upper() not in ("", "US"):
        return None
    return float(number.replace(",", ""))


def _ranges(sentence: str) -> Iterator[tuple[float | None, float | None, int]]:
    for pattern, turned in (
        (_HIGH_FIRST, True),
        (_LOW_FIRST, False),
        (_BETWEEN, False),
    ):
        for found in re.finditer(pattern, sentence, re.I):
            near = sentence[max(0, found.start() - 60) : found.end() + 60]
            total = re.search(
                r"\$[\d.,]+ (?:million|billion)",
                sentence[found.start() : found.end() + 10],
            )
            if total or not re.search(rf"{_PER}|share price", near, re.I):
                continue
            first, second = _money(found[1]), _money(found[2])
            low, high = (second, first) if turned else (first, second)
            yield low, high, found.start()


def _prices(sentences: list[str], whole: str) -> tuple[float, float, str] | None:
    """The one price or range of the offer, or None if it is not certain."""
    ranges, fixed = {}, {}
    for sentence in sentences:
        if re.search(_PAST, sentence, re.I):
            continue
        for low, high, at in _ranges(sentence):
            ranges.setdefault((low, high), _quote(sentence, at))
        ours = re.search(r"\boffer\b|purchase price", sentence, re.I)
        plain = ours and not re.search(_OTHER_DEAL, sentence, re.I)
        for pattern in (*_FIXED, _PLAIN) if plain else _FIXED:
            for found in re.finditer(pattern, sentence, re.I):
                fixed.setdefault(_money(found[1]), _quote(sentence, found.start()))
    if re.search(r"C\$|Cdn\$|\bCAD\b|(?i:in Canadian (?:dollars|currency))", whole):
        return None
    if ranges:
        if len(ranges) != 1:
            return None
        ((low, high), quote), *_ = ranges.items()
        if low is None or high is None or not 0 < low <= high:
            return None
        if any(p is None or not low <= p <= high for p in fixed):
            return None
        return low, high, quote
    # A price range that was not read must not be replaced by one example price.
    if re.search(r"(?i)dutch auction", whole) or re.search(
        rf"(?i)\b(?:not|nor|no) (?:less|greater|more) than {_PRICE} {_PER}", whole
    ):
        return None
    if len(fixed) != 1:
        return None
    ((price, quote),) = fixed.items()
    return None if not price else (price, price, quote)


def _expiries(sentences: list[str]) -> dict[date, str]:
    found: dict[date, str] = {}
    ahead = re.compile(
        rf"\bexpires?\b(?P<mid>(?:(?!\bexpires?\b)[^$]){{0,220}}?)(?P<date>{_DATE})",
        re.I,
    )
    behind = re.compile(
        rf"\bexpires?\b[^$]{{0,60}}?\bon {_DAY}(?P<date>{_DATE}),? at "
        r"[^$]{0,40}?(?:new york|eastern)",
        re.I,
    )
    for sentence in sentences:
        matches = list(behind.finditer(sentence))
        for match in ahead.finditer(sentence):
            mid = match["mid"]
            # "Withdraw any time before it expires, or after ... on [date]".
            if (
                not re.search(r"(?i)\bafter (?!11:59)|accepted", mid)
                and re.search(r"(?i)new york|eastern", mid)
                and re.search(r"(?i)\d:\d\d|midnight|noon", mid)
                and re.search(rf"(?i)(?:\bon|\bday|,) {_DAY}$", mid)
            ):
                matches.append(match)
        for match in matches:
            if day := _day(match["date"]):
                found.setdefault(day, _quote(sentence, match.start()))
    return found


def _odd_lot(sentences: list[str]) -> str | None:
    """The sentence that puts odd lots first, or None if there is no such rule."""
    about = [s for s in sentences if re.search(_ODD, s, re.I)]
    if any(re.search(p, s, re.I) for s in about for p in _NO_RULE):
        return None
    return next((_quote(s) for s in about if re.search(_FIRST, s, re.I)), None)


def _record(
    sentences: list[str], expires: date | None
) -> tuple[date | None, bool, str]:
    """An earlier date on which a holder must already have owned the shares."""
    days: dict[date, str] = {}
    unread = ""
    before = (
        r"\b(?:as of|on|at|since|before|prior to|through)"
        r"(?: (?:the )?close of business(?: on)?,?)? "
    )
    for earlier, sentence in zip(["", *sentences], sentences, strict=False):
        # A list is cut at its semicolons, so the date can stand one part later.
        near = earlier if earlier.endswith(";") else ""
        if not re.search(
            rf"{_ODD}|\bpreference\b|\bpriority\b", f"{near} {sentence}", re.I
        ):
            continue
        for match in re.finditer(rf"(?i){before}{_DAY}({_DATE})", sentence):
            day = _day(match[1])
            if day and day != expires:
                days.setdefault(day, _quote(sentence, match.start()))
        named = rf"(?i){before}(?:the )?(?:record date|announcement|commencement|date hereof|date of (?:(?:this|the) )?(?:offer|announcement|commencement))"
        if re.search(named, sentence):
            unread = unread or _quote(sentence)
    if days:
        first = min(days)
        return first, False, days[first]
    return None, bool(unread), unread


def _own_shares_for_cash(flat: str) -> bool:
    cover = flat[:8000]
    if re.search(r"(?i)offer to exchange", cover[:3000]) or not re.search(
        r"(?i)\bcash\b", cover
    ):
        return False
    if not re.search(
        r"(?i)common (?:stock|shares|units)|ordinary shares|voting shares|"
        r"shares of beneficial interest",
        cover,
    ):
        return False
    bought = re.search(
        r"(?i)(?:purchase for cash|offering to (?:purchase|buy)|"
        r"offer to (?:purchase|buy) (?=(?:up to|all|any)\b))",
        cover,
    )
    if not bought:
        return True
    # The first kind of security named after it is the one being bought.
    kind = re.search(
        r"(?i)\b(options?|warrants?|notes|debentures|preferred (?:stock|shares)|"
        r"common|ordinary|voting)\b",
        cover[bought.end() : bought.end() + 300],
    )
    return not kind or kind[1].lower() in ("common", "ordinary", "voting")


def terms(text: str) -> Terms | None:
    """Read a cash offer for the company's own common shares with an odd-lot rule."""
    flat = _flat(text)
    sentences = _sentences(flat)
    odd = _odd_lot(sentences)
    if not odd or not _own_shares_for_cash(flat) or re.search(_NAV, flat, re.I):
        return None
    quotes = {"odd_lot": odd}
    low = high = expires = None
    if price := _prices(sentences, flat):
        low, high, quotes["price"] = price
    found = _expiries(sentences)
    if len(found) == 1:
        ((expires, quotes["expires"]),) = found.items()
    record, unread, quote = _record(sentences, expires)
    if quote:
        quotes["record_date"] = quote
    return Terms(
        low=low,
        high=high,
        expires=expires,
        record_date=record,
        record_unread=unread,
        quotes=quotes,
    )


def _paid(sentences: list[str], whole: str) -> Ending | None:
    unsure = (
        r"(?i)preliminar|\bexpects?\b|\bwill (?:be )?(?:accept|purchas|announc)|"
        r"\bwould\b|\bif\b|subject to|\bto be (?:accepted|purchased)|"
        # The note under the filing fee names a price that nobody was paid.
        r"filing fee|\bamount is based\b|\b(?:minimum|maximum) (?:[\w-]+ ){0,3}?price\b"
    )
    certain = [s for s in sentences if not re.search(unsure, s) and " may " not in s]
    final = r"(?i)final results|\baccepted (?:[\d,.]+ (?:[\w-]+ ){1,8}?)?for (?:purchase|payment|repurchase)|\b(?:has|have) (?:accepted|purchased)\b"
    if not any(re.search(final, s) for s in certain):
        return None
    if not re.search(r"(?i)\bexpired\b", whole):
        return None
    if re.search(r"(?i)preliminary results", whole) and not re.search(
        r"(?i)final results", " ".join(certain)
    ):
        return None
    prices: dict[float | None, str] = {}
    for sentence in certain:
        patterns = [
            rf"(?:final |clearing )?(?:purchase )?price of ({_PRICE}) (?:net )?{_PER}"
        ]
        if re.search(r"(?i)accept|purchase", sentence):
            patterns.append(rf"\bat ({_PRICE}) {_PER}")
        for pattern in patterns:
            for found in re.finditer(pattern, sentence, re.I):
                prices.setdefault(_money(found[1]), _quote(sentence, found.start()))
    if len(prices) != 1:
        return None
    ((price, quote),) = prices.items()
    return Ending(kind="paid", price=price, quote=quote) if price else None


def ending(text: str) -> Ending | None:
    """Read from an amendment that the offer was paid, withdrawn or extended."""
    flat = _flat(text)
    sentences = _sentences(flat)
    if paid := _paid(sentences, flat):
        return paid
    gone = (
        r"\b(?:has|have|had) (?:terminated|withdrawn|decided to (?:terminate|withdraw)) "
        r"(?:the|its) (?:[\w-]+ ){0,3}?offer\b|"
        r"\boffer (?:has been|was|is) (?:hereby )?(?:terminated|withdrawn)\b|"
        r"\b(?:is terminating|is withdrawing|announced the termination of) "
        r"(?:the|its) (?:[\w-]+ ){0,3}?offer\b|\bwithdrew (?:the|its) (?:tender )?offer\b"
    )
    for sentence in sentences:
        maybe = r"(?i)\bif\b|\bunless\b|\bwould\b|\bcould\b|in the event|right to"
        if re.search(maybe, sentence) or " may " in sentence:
            continue
        if found := re.search(gone, sentence, re.I):
            return Ending(kind="withdrawn", quote=_quote(sentence, found.start()))
    routine = (
        r"(?i),? ?\b(?:unless|as|if) (?:we |it |the company )?(?:may )?(?:the offer )?"
        r"(?:is |be |has been )?(?:further )?extend(?:s|ed)?(?: the offer)?"
    )
    moved = (
        r"(?i)\b(?:has|have|is|are|hereby|being) (?:been |being )?(?:further )?extend|"
        r"\bextends\b|\bextended (?:the|its)\b|\bextension of (?:the|its)\b|"
        r"\bto extend the\b"
    )
    days: dict[date, str] = {}
    extended = False
    for sentence in sentences:
        plain = re.sub(routine, "", sentence)
        if not re.search(moved, plain) or re.search(r"\bif\b|right to|\bmay\b", plain):
            continue
        if not re.search(r"(?i)offer|expiration", plain):
            continue
        extended = True
        for found in re.finditer(rf"(?i){_DATE}", sentence):
            if day := _day(found[0]):
                days.setdefault(day, _quote(sentence, found.start()))
    if extended:
        days = _expiries(sentences) | days
    if not days:
        return None
    last = max(days)
    return Ending(kind="extended", expires=last, quote=days[last])


def nth_after(day: date, n: int) -> date:
    """The n-th trading session after a date, which need not be a session itself."""
    while True:
        day += timedelta(days=1)
        try:
            market_hours(day)
        except ValueError:
            continue
        return advance(day, n - 1)


def follow(expires: date, high: float, amendments: Iterable[dict]) -> End:
    """Apply dated amendments to an offer, in the order they were filed.

    An amendment filed on or after the day of the forced sale comes too late.
    """
    for row in sorted(amendments, key=lambda r: (r["filed"], r["accession"])):
        filed = date.fromisoformat(row["filed"])
        if filed >= nth_after(expires, END_SESSIONS):
            break
        # A raised offer may pay up to its new top.
        high = max([high, *(top for _, top in row.get("ranges", []))])
        if row["kind"] == "extended":
            moved = date.fromisoformat(row["expires"])
            # A date years ahead belongs to a loan or a contract, not to the offer.
            if moved - expires <= LONGEST_EXTENSION:
                expires = max(expires, moved)
        elif row["kind"] == "withdrawn":
            return End("withdrawn", nth_after(filed, 1), None, expires)
        # A price above the offer's own top is more likely a misreading than a gift.
        elif row["kind"] == "paid" and row["price"] <= high and filed >= expires:
            return End("paid", filed, row["price"], expires)
    return End("end not found", nth_after(expires, END_SESSIONS), None, expires)


def worth(low: float, price: float) -> bool:
    return low >= price * (1 + GAP) - 1e-9


def profit(opened: float, money: float, *, fee: float = HANDLING_FEE_USD) -> float:
    """Money received, minus the shares, one purchase, one sale and the offer's fee."""
    return money - SHARES * opened - 2 * TRADE_USD - fee


def splits(frame: pd.DataFrame, after: date, through: date | None = None) -> float:
    """The product of the split ratios dated after one day, up to another."""
    column = frame["Stock Splits"]
    chosen = column[column.index > pd.Timestamp(after)]
    if through is not None:
        chosen = chosen[chosen.index <= pd.Timestamp(through)]
    return float(np.prod(chosen[chosen.fillna(0) > 0].to_numpy(dtype=float)))


def listed(edgar: Edgar) -> dict[int, str]:
    return {row["cik"]: row["ticker"] for row in edgar.listings() if on_exchange(row)}


def index(edgar: Edgar, quarters: Iterable[tuple[int, int]]) -> list[dict]:
    """Offers and their amendments, one row per filing and company named in it."""
    forms = (OFFER, AMENDMENT)
    return [row for y, q in quarters for row in index_rows(edgar, y, q, forms)]


def quarters(first: date, last: date) -> list[tuple[int, int]]:
    found = [(y, q) for y in range(first.year, last.year + 1) for q in range(1, 5)]
    ends = [(d.year, (d.month + 2) // 3) for d in (first, last)]
    return [x for x in found if ends[0] <= x <= ends[1]]


def filing(row: dict) -> Filing:
    folder = f"{row['cik']}/{row['accession'].replace('-', '')}"
    return Filing(
        cik=row["cik"],
        ticker=row["ticker"],
        accession=row["accession"],
        accepted=row["filed"],
        items=(),
        url=f"{ARCHIVES}/data/{folder}/{row['accession']}.txt",
    )


def one_each(rows: Iterable[dict], tickers: dict[int, str]) -> list[dict]:
    """One row per filing, under the listed company if the index names one."""
    found: dict[str, dict] = {}
    for row in sorted(rows, key=lambda r: (r["filed"], r["accession"], r["cik"])):
        row = row | {"ticker": tickers.get(row["cik"])}
        if row["accession"] not in found or row["ticker"]:
            found[row["accession"]] = row
    return list(found.values())


def price_ranges(text: str) -> list[list[float]]:
    """Every price range in an amendment, to notice one that is not the offer's own."""
    sentences = _sentences(_flat(text))
    found = {(a, b) for s in sentences for a, b, _ in _ranges(s) if a and b}
    return [list(pair) for pair in sorted(found)]


def repriced(low: float, high: float, amendments: Iterable[dict]) -> bool:
    return any(pair != [low, high] for r in amendments for pair in r["ranges"])


def _missing(exc: requests.HTTPError) -> bool:
    return exc.response is not None and exc.response.status_code == 404


def read_offer(edgar: Edgar, row: dict) -> dict:
    """The terms of a new offer, or why it is left out."""
    if not row["ticker"]:
        return row | {"terms": None, "left_out": "not on a stock exchange"}
    row = row | {"url": filing(row).url}
    try:
        found = terms(plain_text(edgar.offer_page(filing(row))))
    except requests.HTTPError as exc:
        if not _missing(exc):
            raise
        return row | {"terms": None, "left_out": "the SEC has no page for it"}
    # A PDF alone cannot be read. It must not stop every later night.
    except ValueError as exc:
        return row | {"terms": None, "left_out": str(exc)}
    if found is None:
        return row | {
            "terms": None,
            "left_out": "not a cash offer for common shares with an odd-lot rule",
        }
    reason = "record date" if found.restricted else None
    if not reason and not found.complete:
        reason = "read it yourself"
    return row | {"terms": found.model_dump(mode="json"), "left_out": reason}


def read_amendment(edgar: Edgar, row: dict) -> dict:
    text = ""
    try:
        text = edgar.amendment_text(filing(row))
        found = ending(text)
    except requests.HTTPError as exc:
        if not _missing(exc):
            raise
        found = None
    empty = {"kind": None, "price": None, "expires": None, "quote": None}
    kept = {k: row[k] for k in ("accession", "filed")} | {"ranges": price_ranges(text)}
    return kept | (found.model_dump(mode="json") if found else empty)


def amendments_of(offer: dict, offers: Sequence[dict], rows: Iterable[dict]) -> list:
    """A company's amendments belong to its latest offer filed before them."""
    later = [
        o["filed"]
        for o in offers
        if o["cik"] == offer["cik"] and o["filed"] > offer["filed"]
    ]
    end = min(later, default="9999")
    return [
        r
        for r in rows
        if r["cik"] == offer["cik"] and offer["filed"] <= r["filed"] < end
    ]


def collect(edgar: Edgar, root: Path, *, today: date | None = None) -> dict:
    """Save every offer since 2015 of companies listed today. Safe to resume."""
    root.mkdir(parents=True, exist_ok=True)
    path, left, done = (
        root / "filings.jsonl",
        root / "left.jsonl",
        root / "coverage.json",
    )
    if done.is_file():
        return json.loads(done.read_text())
    today = today or datetime.now(UTC).date()
    tickers = listed(edgar)
    found = index(edgar, quarters(FIRST_DAY, today))
    offers = one_each((r for r in found if r["form"] == OFFER), tickers)
    offers = [r for r in offers if r["filed"] >= str(FIRST_DAY)]
    changes = one_each((r for r in found if r["form"] == AMENDMENT), tickers)
    seen = {r["accession"] for p in (path, left) for r in read_rows(p)}
    for row in offers:
        if row["accession"] in seen:
            continue
        row = read_offer(edgar, row)
        if row["terms"] is None:
            append_row(left, row)
            continue
        read = []
        if row["left_out"] is None:
            for change in amendments_of(row, offers, changes):
                read.append(read_amendment(edgar, change | {"ticker": row["ticker"]}))
        append_row(path, row | {"amendments": read})
    rows = read_rows(path)
    report = {
        "offers_in_index": len(offers),
        "with_odd_lot_rule": len(rows),
        "complete": sum(r["left_out"] is None for r in rows),
        "left_out": dict(
            Counter(r["left_out"] for r in (*rows, *read_rows(left)) if r["left_out"])
        ),
    }
    done.write_text(json.dumps(report, indent=2) + "\n")
    return report


def save_prices(root: Path) -> dict:
    """Freeze the prices of the companies that made these offers."""
    return earnings.save_prices(root)


def _trade(row: dict, frames: dict[str, pd.DataFrame], through: date) -> dict:
    """One past offer as a paper trade, with every number, or why it is no trade."""
    found = Terms.model_validate_json(json.dumps(row["terms"]))
    assert found.low is not None and found.high is not None and found.expires
    filed = date.fromisoformat(row["filed"])
    buy = nth_after(filed, 2)
    line = {
        "ticker": row["ticker"],
        "accession": row["accession"],
        "url": row["url"],
        "filed": row["filed"],
        "low": found.low,
        "high": found.high,
        "buy": str(buy),
    }

    def no(reason: str) -> dict:
        return line | {"dropped": reason}

    if buy > through:
        return no("not finished")
    early = [a for a in row["amendments"] if a["filed"] < str(buy)]
    known = follow(found.expires, found.high, early)
    if known.how != "end not found":
        return no("ended before the purchase")
    if known.expires < nth_after(buy, MIN_SESSIONS):
        return no("expires too soon")
    if repriced(found.low, found.high, early):
        return no("price changed before the purchase")
    end = follow(found.expires, found.high, row["amendments"])
    line |= {"expires": str(end.expires), "how": end.how}
    if row["ticker"] not in frames:
        return no("no prices")
    frame = frames[row["ticker"]]
    good = frame[usable(frame)]
    if pd.Timestamp(buy) not in good.index:
        return no("no price on the day of purchase")
    # The offer's price is in the shares of its filing day. Yahoo restates later.
    opened = float(good.loc[pd.Timestamp(buy), "Open"]) * splits(frame, filed)
    line["open"] = opened
    if end.session > through:
        return no("not finished")
    if end.how == "paid":
        assert end.price is not None
        sold, price = end.session, end.price
    else:
        later = good.loc[pd.Timestamp(end.session) :]
        if later.empty:
            return no("no price to sell at")
        sold = later.index[0].date()
        price = float(later["Open"].iloc[0]) * splits(frame, filed)
    # The company restates an open offer after a split, which the terms do not show.
    if splits(frame, filed, sold) != 1:
        return no("split during the offer")
    if not worth(found.low, opened):
        return no("no gap at the open")
    money = SHARES * price
    return line | {
        "end": str(sold),
        "price": price,
        "money": round(money, 2),
        "profit": round(profit(opened, money), 2),
        "profit_without_fee": round(profit(opened, money, fee=0), 2),
    }


def summary(profits: Sequence[float]) -> dict:
    """The average profit per offer and its 95% range, resampling offers."""
    result: dict = {"offers": len(profits)}
    if not profits:
        return result
    values = np.asarray(profits, dtype=float)
    rng = np.random.default_rng(20261224)
    means = values[rng.integers(0, len(values), (DRAWS, len(values)))].mean(axis=1)
    low, high = np.quantile(means, [0.025, 0.975])
    return result | {
        "mean_usd": round(float(values.mean()), 2),
        "low_usd": round(float(low), 2),
        "high_usd": round(float(high), 2),
        "median_usd": round(float(np.median(values)), 2),
        "worst_usd": round(float(values.min()), 2),
        "total_usd": round(float(values.sum()), 2),
        "with_a_profit": round(float((values > 0).mean()), 3),
    }


def verdict(main: dict) -> str:
    if not main["offers"]:
        return "inconclusive"
    # A small average stays small even when it is sure, so failing comes first.
    if main["offers"] >= MIN_OFFERS and main["high_usd"] < SMALL_PROFIT_USD:
        return "fail"
    if (
        main["offers"] >= MIN_OFFERS
        and main["low_usd"] > 0
        and main["with_a_profit"] >= MIN_WINNERS
    ):
        return "pass"
    return "inconclusive"


def measure(root: Path) -> dict:
    through = frozen_sessions(root)[-1]
    digest = hashlib.sha256((root / "filings.jsonl").read_bytes())
    frames = {}
    for path in sorted((root / "prices").glob("*.csv")):
        digest.update(path.name.encode() + path.read_bytes())
        frames[path.stem] = pd.read_csv(path, index_col=0, parse_dates=True)
    rows = sorted(
        (r for r in read_rows(root / "filings.jsonl") if r["left_out"] is None),
        key=lambda r: (r["filed"], r["accession"]),
    )
    offers = [_trade(row, frames, through) for row in rows]
    traded = [o for o in offers if "profit" in o]
    main = summary([o["profit"] for o in traded])
    return {
        "through": str(through),
        "inputs": digest.hexdigest(),
        "complete_offers": len(rows),
        "dropped": dict(Counter(o["dropped"] for o in offers if "dropped" in o)),
        "profit": main,
        "profit_without_fee": summary([o["profit_without_fee"] for o in traded]),
        "by_end": {
            how: summary([o["profit"] for o in traded if o["how"] == how])
            for how in ("paid", "withdrawn", "end not found")
        },
        "offers": offers,
        "verdict": verdict(main),
    }
