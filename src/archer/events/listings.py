"""Find new stock market listings in the SEC's list and keep their dates and numbers.

A company registers with form S-1, F-1 or S-11 before it sells shares to the public
for the first time. The final prospectus (424B1 or 424B4) then names the price. All of
this is public, so it gives no edge. Nothing here gives advice or places an order.
"""

import json
import re
from calendar import monthrange
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import requests

from ..companies.table import is_fund
from ..records import Contract
from .edgar import (
    NEW_YORK,
    Edgar,
    document_url,
    flat_text,
    named_rows,
    on_exchange,
    plain_text,
)
from .files import load_json, write_whole
from .offers import quarters

STATE = "companies.json"
REGISTRATIONS = ("S-1", "F-1", "S-11")
AMENDED = (*REGISTRATIONS, *(f"{form}/A" for form in REGISTRATIONS))
PROSPECTUSES = ("424B1", "424B4")
REPORTS = ("10-Q", "10-K", "20-F")
# A company that filed one of these before its prospectus was public already.
ALREADY_PUBLIC = (*REPORTS, "40-F")
WITHDRAWAL = "RW"
# Filed on every business day, so it shows how far the SEC's list goes.
EVERY_DAY = "8-K"
FORMS = (*AMENDED, *PROSPECTUSES, *REPORTS, WITHDRAWAL, EVERY_DAY)
BLANK_CHECK = "6770"
FIRST_LOOK = timedelta(days=400)
# Filings can enter the list late.
AGAIN = timedelta(days=10)
STALE = timedelta(days=5)
# How long a new company may lack its ticker or exchange.
NO_TICKER = timedelta(days=30)
LEFT_KEPT = timedelta(days=60)
# Months that a company stays in the file.
KEPT = 24
# Nights on which a missing page is asked for before Archer gives up.
PAGE_NIGHTS = 10
# A new registration after such a pause starts a new try.
NEW_TRY = timedelta(days=365)
# The SEC also answers 403 for a file that does not exist.
MISSING = (403, 404)
MOST_FAILURES = 5
# A shorter period is about something else, such as the underwriters' 30-day option.
SHORTEST_LOCKUP = 60

_MONEY = r"\$(\d[\d,]*\.\d\d)(?![\d,])"
_PRICE_SENTENCE = (
    r"(?<!assumed )(?<!if the )initial public offering price(?: per share)?"
    r"(?: of (?:our |the )?[\w ]{0,40}?(?:stock|shares))? (?:is|will be) "
    rf"{_MONEY}(?! (?:higher|lower|greater|less))"
)
_PRICE_ROW = (
    r"(?<!assumed )(?<!assumed initial )\b(initial )?public offering price(?: per share)?(?: ?\(\d\))?:? ?"
    rf"{_MONEY}(?: ?\(\d\))?(?: \$(\d[\d,]*(?:\.\d\d)?))?"
)
_COMPANY_SHARES = (
    r"\b(?:[Ww]e are|(?:Inc|Corp|Corporation|Ltd|Limited|plc|LLC|Company|Holdings)\b"
    r"[.,]? is) offering (\d[\d,]{3,}) (?:shares|ordinary shares|American Depositary)"
)
_COVER_SHARES = (
    r"(?i)(\d{1,3}(?:,\d{3})+) (?:(?:class [a-z] )?(?:common |ordinary |american "
    r"depositary )?)shares(?: of (?:class [a-z] )?common stock)?"
)
_DATE = (
    r"(?:January|February|March|April|May|June|July|August|September|October|"
    r"November|December) \d{1,2}, \d{4}"
)
_AGREED = r"(?i)\bagree|\block-?up\b|market stand-?off"
_LOCKUP = r"(?i)\block-?up\b|market stand-?off"
_FORBIDS = (
    r"(?i)\b(?:will|may|shall) not\b|\bcannot\b|\bnot(?:,| to\b)|"
    r"\b(?:restricted|prohibited) from"
)
_SELLING = (
    r"(?i)\b(?:sell|sold|sale|sales|selling|offer|dispos\w+|transfer\w*|pledge)\b"
)
# Other rules that use the same words: a tax on foreign holders, the notice to dealers,
# the underwriters' option to buy more and their own warrants.
_OTHER_RULE = (
    r"(?i)\ball dealers\b|\boption\b[^.]{0,120}?\bto purchase up to\b|"
    r"granted (?:to )?the underwriters[^.]{0,80}?\boption\b|"
    r"(?:representative|underwriter)\S{0,3} warrants?\b|"
    r"warrants? (?:issued |to be issued )?to the (?:representative|underwriter)"
)
_DAYS = r"(?<![\d,])(\d{2,4})\)?(st|nd|rd|th)?[- ](?:calendar )?days?\b"
# What must follow a number of days: the start from which they count.
_FROM = (
    r"(?i)(?: period)?(?: ?\((?:[^()]|\([^()]*\))*\))?,? (?:after|from|following)"
    r"(?: and including)? (?:(the date of (?:this|the|this final|the final) prospectus|"
    rf"the closing of (?:this|the) offering)|({_DATE}))"
)
_MONTHS = (
    r"(?i)\b(?:\d{1,2}|one|two|three|four|five|six|nine|twelve|fifteen|eighteen|"
    r"twenty-four|thirty-six)\)?[- ](?:months?|years?)\b"
    # Without this start, the time belongs to another contract.
    r"(?=[^.;]{0,40}?\b(?:prospectus|offering)\b)"
)
# The end then depends on something that nobody knows yet.
_LATER = r"(?i)\bthe (?:later|latest|longer) (?:of|to occur)\b"
_SPELLED = r"(?i)\b(?:sixty|ninety|hundred)(?:[- ](?:and[- ])?[a-z]+){0,2} days?\b"
_EARLY = r"(?i)early (?:lock-?up )?release|tier \d release date"
# Shares set free once the company has reported its results.
_RESULTS = (r"(?i)\breleased\b", r"(?i)\bearnings\b|\btrading days?\b", _LOCKUP)
_TABLE_DAY = (
    r"(?i)\((?:the )?(\d+)(?:st|nd|rd|th) day after the date of "
    r"(?:this|the|the final) prospectus"
)
# A price for shares with a warrant is not the price of a share.
_UNIT_OFFER = (
    r"(?i)\bunits?\b[^.]{0,80}?\b(?:consist\w*|compris\w+|composed) of\b"
    r"[^.]{0,200}?\bwarrants?\b"
)
# A depositary share or a unit can stand for several shares.
_NO_TOTAL = (
    r"(?i)american depositary (?:share|receipt)|\bADSs?\b|\b(?:per|each) unit\b|"
    r"\d(?:,\d{3})+ units\b|\bunits consisting\b"
)

Clock = Callable[[], datetime]


class Facts(Contract):
    """What a final prospectus says. None means that it could not be read for sure."""

    price: float | None = None
    raised: float | None = None
    dated: date | None = None
    lockup_days: int | None = None
    staged: bool | None = None


def _number(words: str) -> float:
    return float(words.replace(",", ""))


def _only[T](found: set[T]) -> T | None:
    return next(iter(found)) if len(found) == 1 else None


def _day(words: str) -> date | None:
    try:
        return datetime.strptime(words.title(), "%B %d, %Y").date()
    except ValueError:
        return None


def _matches(pattern: str, flat: str) -> list[re.Match]:
    """Matches that state a price, not one that is assumed, estimated or a range."""
    found = []
    for match in re.finditer(pattern, flat, re.I):
        lead = re.split(r"[.;] ", flat[max(0, match.start() - 40) : match.start()])[-1]
        ranged = re.match(r" ?(?:to|and|-) ?\$", flat[match.end() :])
        if not ranged and not re.search(r"(?i)\bif\b|assum|estimat", lead):
            found.append(match)
    return found


def _offer(text: str, flat: str) -> tuple[float | None, float | None]:
    """The price per share and the total that the shares on sale cost."""
    prices = {_number(m[1]) for m in _matches(_PRICE_SENTENCE, flat)}
    totals = set()
    for match in _matches(_PRICE_ROW, flat):
        initial, each, total = match.groups()
        # A small second number is another column, not the total.
        big = total and _number(total) >= 1000 * _number(each)
        if initial or big:
            prices.add(_number(each))
        if big:
            totals.add(_number(total))
    price = None if re.search(_UNIT_OFFER, flat) else _only(prices)
    raised = _only(totals)
    holders = re.search(r"(?i)selling (?:stock|share|security|unit)holders?", flat)
    if raised is None and price and not holders and not re.search(_NO_TOTAL, flat):
        company = {int(_number(n)) for n in re.findall(_COMPANY_SHARES, flat)}
        lines = (line.strip() for line in text[:5000].splitlines())
        cover = {
            int(_number(found[1]))
            for found in (re.fullmatch(_COVER_SHARES, line) for line in lines)
            if found
        }
        if shares := _only(cover | company):
            raised = price * shares
    return price, raised


def _dated(text: str, flat: str) -> date | None:
    said = rf"(?i)(?:prospectus dated|the date of this prospectus is) ({_DATE})"
    found = {_day(words) for words in re.findall(said, flat)}
    if not found:
        lines = (line.strip() for line in text[:6000].splitlines())
        found = {_day(x) for x in lines if re.fullmatch(_DATE, x, re.I)}
    return _only(found - {None})


def _lengths(sentence: str, dated: date | None) -> set[int]:
    """The days in a sentence that counts from the prospectus or the offering."""
    anchored = False
    found = set()
    for match in re.finditer(_DAYS, sentence):
        before = sentence[: match.start()]
        start = re.match(_FROM, sentence[match.end() :])
        anchored |= bool(start and (start[1] or (dated and _day(start[2]) == dated)))
        # "The 181st day" is the first free day, unless a period ends on it.
        if match[2] and not re.search(r"ending on (?:and including )?the $", before):
            continue
        if re.search(r"(?i)\b(?:beginning|commencing|starting) $", before):
            continue
        if int(match[1]) >= SHORTEST_LOCKUP:
            found.add(int(match[1]))
    return found if anchored else set()


def _lockup(flat: str, dated: date | None) -> tuple[int | None, bool | None]:
    """The longest lock-up in days, and whether some holders are free earlier."""
    counted: set[int] = set()
    doubtful: set[int] = set()
    early = bool(re.search(_EARLY, flat))
    for sentence in re.split(r"(?<=[.!?]) +", flat):
        early |= all(re.search(part, sentence) for part in _RESULTS)
        forbids = re.search(_FORBIDS, sentence)
        if not (
            re.search(_AGREED, sentence)
            and (forbids or re.search(_LOCKUP, sentence))
            and re.search(_SELLING, sentence)
        ):
            continue
        rule = re.search(r"Rule (?:144|701)\b", sentence)
        if re.search(_OTHER_RULE, sentence) or (
            rule and not re.search(r"\bagree[sd]?\b", sentence)
        ):
            continue
        # None of these can be turned into days for sure, and it may be the longest.
        if any(re.search(x, sentence) for x in (_MONTHS, _SPELLED, _LATER)):
            return None, None
        if forbids:
            found = _lengths(sentence, dated)
            # "365 days, or 180 days in the case of our directors."
            early |= len(found) > 1
            (doubtful if re.search(r"(?i)\btax\b", sentence) else counted).update(found)
    days = max(counted, default=None)
    # A skipped sentence about tax may be the lock-up itself, with its exceptions.
    if days is None or max(doubtful, default=0) > days:
        return None, None
    table = (int(n) for n in re.findall(_TABLE_DAY, flat))
    return days, early or any(SHORTEST_LOCKUP <= n < days for n in table)


def facts(page_text: str) -> Facts:
    """Read a final prospectus, given as plain text."""
    flat = re.sub(r"(?:\. ?){3,}", " ", flat_text(page_text))
    # The full stops of these banks would cut a sentence in two.
    flat = re.sub(r"\bN\. ?A\.(?= [a-z])", "NA", flat)
    flat = re.sub(r"\bJ\. ?P\.", "JP", flat)
    price, raised = _offer(page_text, flat)
    dated = _dated(page_text, flat)
    days, staged = _lockup(flat, dated)
    return Facts(
        price=price,
        raised=raised,
        dated=dated,
        lockup_days=days,
        staged=staged,
    )


def add_months(day: date, months: int) -> date:
    """The same day some months later, or the last day of a month that is shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def dates(company: dict) -> dict[str, str | None]:
    """The days that follow from a company's price date and lock-up."""
    priced = company["priced"] and date.fromisoformat(company["priced"])
    days = company["lockup_days"]

    def later(months: int) -> str | None:
        return str(add_months(priced, months)) if priced else None

    return {
        "insiders_free": str(priced + timedelta(days=days))
        if priced and days
        else None,
        "lag_from": later(6),
        "lag_to": later(24),
        # The stock score needs a year of prices and skips the last month.
        "rated_from": later(13),
    }


def _bare(name: str) -> list[str]:
    words = (re.sub(r"[\W_]", "", word) for word in name.casefold().split())
    return [word for word in words if word]


def is_named(company: str, cik: int, names: Sequence[str]) -> bool:
    """Whether one of the names is this company's SEC number, or the start of its name
    as whole words."""
    words = _bare(company)
    starts = {"".join(words[:n]) for n in range(1, len(words) + 1)}
    return any(
        int(name) == cik if name.isdecimal() else "".join(_bare(name)) in starts
        for name in (name.strip() for name in names)
    )


def _key(accession: str, cik: int) -> str:
    # Companies that file together share one accession number.
    return f"{accession} {cik}"


def _address(cik: int, accession: str, document: str) -> str:
    return document_url(cik, accession, document or f"{accession}.txt")


def _filed(about: dict, forms: Sequence[str]) -> list[tuple[str, str, str, str]]:
    """The day, form, accession and main document of each such filing, oldest first."""
    table = about["filings"]["recent"]
    keys = ("filingDate", "form", "accessionNumber", "primaryDocument")
    rows = zip(*(table[k] for k in keys), strict=True)
    return sorted((row for row in rows if row[1] in forms), key=lambda row: row[0])


def _left_out(about: dict, filed: str, named: bool) -> str | None:
    """Why this is not the first sale of a real company."""
    sic = str(about.get("sic") or "")
    earlier = any(day < filed for day, *_ in _filed(about, ALREADY_PUBLIC))
    if earlier or about["filings"]["files"]:
        return "public before"
    # The owner asked for a named company, so its kind does not matter.
    if named:
        return None
    if sic == BLANK_CHECK:
        return "blank check company"
    if is_fund(about["name"], sic):
        return "fund"
    if not _filed(about, AMENDED):
        return "no registration"
    return None


def _track(entry: dict, day: str, form: str, filing: str) -> None:
    """Note one registration, amendment or withdrawal. They must come oldest first."""
    if form == WITHDRAWAL:
        if day >= (entry["filed"] or day):
            entry["withdrawn"] = day
        return
    resumed = bool(entry["withdrawn"]) and day > entry["withdrawn"]
    pause = date.fromisoformat(day) - date.fromisoformat(entry["newest"] or day)
    if not entry["filed"] or form in REGISTRATIONS and (resumed or pause > NEW_TRY):
        entry["filed"], entry["filing"] = day, filing
    if resumed:
        # An amendment alone shows that another registration still stands.
        entry["withdrawn"] = None
    entry["newest"] = max(entry["newest"] or day, day)


def _in_order(day: str, form: str) -> tuple[str, bool]:
    return day, form == WITHDRAWAL


def _new(cik: int, about: dict, rows: list[dict]) -> dict:
    """A company's entry, with the first registration of its newest try."""
    found = [
        (day, form, _address(cik, accession, document))
        for day, form, accession, document in _filed(about, (*AMENDED, WITHDRAWAL))
    ]
    if not any(form in AMENDED for _, form, _ in found):
        # The company's page can lag behind the list.
        found += [
            (r["filed"], r["form"], _address(cik, r["accession"], ""))
            for r in rows
            if r["form"] in (*AMENDED, *PROSPECTUSES)
        ]
    names = ("filed", "newest", "filing", "withdrawn", "priced", "prospectus", "price")
    more = ("raised", "lockup_days", "staged", "ticker", "exchange", "first_report")
    entry = {"name": about["name"], "named": False} | dict.fromkeys((*names, *more))
    for day, form, filing in sorted(found, key=lambda x: _in_order(*x[:2])):
        _track(entry, day, form, filing)
    return entry


def _price(cik: int, entry: dict, about: dict, row: dict) -> None:
    """Note the prospectus. Its numbers are read in a later step."""
    accession = row["accession"]
    found = [x for x in _filed(about, PROSPECTUSES) if x[2] == accession]
    if not found:
        raise LookupError(f"{accession} is not on the company's page yet")
    entry["prospectus"] = _address(cik, accession, found[0][3])
    entry["priced"], entry["withdrawn"] = row["filed"], None
    entry["unread"] = {"filed": row["filed"], "nights": 0, "tried": None}
    entry["accession"], entry["prospectus_filed"] = accession, row["filed"]


def _read(entry: dict, edgar: Edgar, today: date) -> None:
    wait = entry["unread"]
    try:
        page = edgar.document(entry["prospectus"])
    except requests.HTTPError as exc:
        if exc.response is None or exc.response.status_code not in MISSING:
            raise
        wait["nights"] += 1
        wait["tried"] = str(today)
        if wait["nights"] >= PAGE_NIGHTS:
            del entry["unread"]
        return
    found = facts(plain_text(page))
    filed = date.fromisoformat(wait["filed"])
    # A date after the filing, or long before it, belongs to something else.
    if found.dated and filed - NO_TICKER <= found.dated <= filed:
        entry["priced"] = str(found.dated)
    for key in ("price", "raised", "lockup_days", "staged"):
        entry[key] = getattr(found, key)
    del entry["unread"]


def _listed(entry: dict, about: dict) -> None:
    pairs = zip(about.get("tickers", []), about.get("exchanges", []), strict=True)
    for ticker, exchange in pairs:
        if ticker and on_exchange({"exchange": exchange}):
            entry["ticker"], entry["exchange"] = ticker, exchange
            return


def _follow(cik: int, entry: dict, rows: list[dict]) -> None:
    """Note what the list's newer lines say about the try or the first report."""
    for row in sorted(rows, key=lambda r: _in_order(r["filed"], r["form"])):
        form, day = row["form"], row["filed"]
        if not entry["priced"]:
            if form in (*AMENDED, WITHDRAWAL):
                _track(entry, day, form, _address(cik, row["accession"], ""))
        elif form in REPORTS and day > entry["priced"]:
            report = entry["first_report"]
            if not report or day < report["filed"]:
                entry["first_report"] = {"form": form, "filed": day}


def _open(rows: list[dict], forms: Sequence[str], left: dict) -> list[dict]:
    """The lines of these forms that were not left out before."""
    return sorted(
        (
            r
            for r in rows
            if r["form"] in forms and _key(r["accession"], r["cik"]) not in left
        ),
        key=lambda r: (r["filed"], r["accession"]),
    )


def _concerns(rows: list[dict], left: dict, names: Sequence[str]) -> bool:
    """Whether these lines can bring a company into the file."""
    return bool(_open(rows, PROSPECTUSES, left)) or any(
        is_named(r["name"], r["cik"], names) for r in _open(rows, AMENDED, left)
    )


def _visit(
    cik: int,
    entry: dict | None,
    rows: list[dict],
    left: dict,
    names: Sequence[str],
    edgar: Edgar,
    today: date,
    asked: list[int],
) -> dict | None:
    """Bring one company up to date. Return its entry, or None if it has none."""
    pages: dict[int, dict] = {}

    def about() -> dict:
        if cik not in pages:
            asked.append(cik)
            pages[cik] = edgar.about(cik)
        return pages[cik]

    sold = _open(rows, PROSPECTUSES, left)
    named = bool(entry and entry["named"]) or any(
        is_named(r["name"], cik, names) for r in rows
    )
    if entry is None:
        lines = sold or _open(rows, AMENDED, left)
        if reason := _left_out(about(), lines[0]["filed"], named):
            for r in lines:
                left[_key(r["accession"], cik)] = [reason, r["filed"]]
            return None
        entry = _new(cik, about(), rows)
    elif rows:
        entry["name"] = max(rows, key=lambda r: r["filed"])["name"]
    entry["named"] = named
    if sold and not entry["priced"]:
        _price(cik, entry, about(), sold[0])
    if entry["priced"] and not entry["ticker"]:
        _listed(entry, about())
        waited = today - date.fromisoformat(entry["prospectus_filed"])
        if not entry["ticker"] and not named and waited > NO_TICKER:
            key = _key(entry["accession"], cik)
            left[key] = ["not on an exchange", entry["prospectus_filed"]]
            return None
    if "unread" in entry and entry["unread"]["tried"] != str(today):
        asked.append(cik)
        _read(entry, edgar, today)
    if pages:
        entry["name"] = pages[cik]["name"]
    _follow(cik, entry, rows)
    return entry


def _gone(entry: dict, today: date) -> bool:
    since = date.fromisoformat(entry["priced"] or entry["newest"])
    return today > add_months(since, KEPT)


def _index(edgar: Edgar, since: date, today: date) -> list[dict]:
    wanted = quarters(since, today)
    rows: list[dict] = []
    for number, (year, quarter) in enumerate(wanted):
        try:
            rows += named_rows(edgar, year, quarter, FORMS)
        except requests.HTTPError as exc:
            # The SEC opens the index of a quarter only after its first business day.
            code = None if exc.response is None else exc.response.status_code
            if not 0 < number == len(wanted) - 1 or code not in (403, 404):
                raise
    return [r for r in rows if str(since) <= r["filed"] <= str(today)]


def _save(root: Path, state: dict) -> None:
    write_whole(root / STATE, json.dumps(state, sort_keys=True) + "\n")


def _listed_now(entry: dict | None) -> bool:
    return bool(entry and entry["priced"] and entry["ticker"])


def _no_page(
    cik: int, entry: dict | None, rows: list[dict], left: dict, names: Sequence[str]
) -> None:
    """Leave out a company whose page stays missing."""
    for r in _open(rows, (*PROSPECTUSES, *AMENDED), left):
        if r["form"] in PROSPECTUSES or is_named(r["name"], cik, names):
            left[_key(r["accession"], cik)] = ["no company page", r["filed"]]
    if entry and "accession" in entry:
        key = _key(entry["accession"], cik)
        left[key] = ["no company page", entry["prospectus_filed"]]


def _counted(cik: str, missing: dict, today: date) -> int:
    """Count one more night on which this company's page is missing."""
    nights, last = missing.get(cik, [0, None])
    if last != str(today):
        missing[cik] = [nights + 1, str(today)]
    return missing[cik][0]


def run(
    root: Path,
    *,
    names: Sequence[str],
    edgar: Edgar,
    clock: Clock = lambda: datetime.now(UTC),
) -> dict:
    """Read one night's filings and update the file of new listings. Safe to repeat."""
    today = clock().astimezone(NEW_YORK).date()
    state = load_json(root / STATE) or {"through": None, "companies": {}, "left": {}}
    companies, left = state["companies"], state["left"]
    retry = state.setdefault("retry", {})
    missing = state.setdefault("missing", {})
    through = state["through"]
    since = date.fromisoformat(through) - AGAIN if through else today - FIRST_LOOK
    problems: Counter[str] = Counter()
    try:
        rows = _index(edgar, since, today)
    except requests.RequestException as exc:
        rows = []
        problems[f"the SEC's list: {type(exc).__name__}"] += 1
    newest = max((r["filed"] for r in rows), default=through)

    found: dict[str, dict[str, dict]] = {}
    for row in [*(r for kept in retry.values() for r in kept), *rows]:
        if row["form"] != EVERY_DAY:
            key = f"{row['accession']} {row['form']}"
            found.setdefault(str(row["cik"]), {})[key] = row
    waiting = {
        cik
        for cik, e in companies.items()
        if "unread" in e or e["priced"] and not e["ticker"]
    }
    wanted = {
        cik
        for cik, lines in found.items()
        if cik in companies or _concerns(list(lines.values()), left, names)
    }
    for cik in retry.keys() - wanted:
        del retry[cik]
    # Companies that failed before go last, so that they cannot stop all the others.
    todo = sorted(wanted | waiting, key=lambda cik: (cik in retry, int(cik)))
    new, failed, failures = [], set(), 0
    for cik in todo:
        lines = list(found.get(cik, {}).values())
        before = companies.get(cik)
        if failures >= MOST_FAILURES:
            if lines:
                retry[cik] = lines
            continue
        # Work on copies, so that a failure leaves no half finished company behind.
        draft = json.loads(json.dumps(before))
        dropped, asked, entry = dict(left), [], before
        try:
            entry = _visit(int(cik), draft, lines, dropped, names, edgar, today, asked)
        except (requests.RequestException, LookupError) as exc:
            failures += 1
            failed.add(cik)
            if lines:
                retry[cik] = lines
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code in MISSING and _counted(cik, missing, today) >= PAGE_NIGHTS:
                _no_page(int(cik), before, lines, left, names)
                for kept in (companies, retry, missing):
                    kept.pop(cik, None)
                failed.discard(cik)
            _save(root, state)
        else:
            failures = 0 if asked else failures
            changed = entry != before or dropped != left or cik in retry
            left.update(dropped)
            retry.pop(cik, None)
            missing.pop(cik, None)
            if entry is None:
                companies.pop(cik, None)
            else:
                companies[cik] = entry
                first = before is None and entry["named"]
                if first or _listed_now(entry) and not _listed_now(before):
                    new.append(cik)
            if changed:
                _save(root, state)
    if failures >= MOST_FAILURES:
        problems[f"stopped after {MOST_FAILURES} failures in a row"] += 1

    for cik in [c for c, e in companies.items() if _gone(e, today)]:
        del companies[cik]
    state["through"] = newest
    if newest:
        oldest = str(date.fromisoformat(newest) - LEFT_KEPT)
        state["left"] = {a: v for a, v in left.items() if v[1] >= oldest}
    _save(root, state)
    if newest is None or today - date.fromisoformat(newest) > STALE:
        problems[f"the SEC's list ends on {newest}"] += 1
    added = sorted(companies[c]["name"] for c in new if c in companies)
    unread = sorted(
        e["name"]
        for e in companies.values()
        if e["priced"] and (e["price"] is None or e["lockup_days"] is None)
    )
    return {
        "through": newest,
        "followed": len(companies),
        "new": added,
        "unread": unread,
        "waiting": len(failed | retry.keys()),
        "problems": [f"{kind} ({count})" for kind, count in problems.items()],
        "summary": f"{len(added)} new of {len(companies)} followed listings, "
        f"{len(unread)} with a price or lock-up not read.",
    }
