"""Read company filings from the SEC, slowly and with a contact address."""

import gzip
import html
import os
import re
import threading
import time
from bisect import bisect_left
from collections.abc import Collection, Iterator, Sequence
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

from ..records import Contract, Identifier
from ..sessions import market_hours

NEW_YORK = ZoneInfo("America/New_York")
# The SEC allows ten requests per second.
PAUSE = 0.2
# A busy or slow server can answer later.
RETRIED = (429, 500, 502, 503, 504)
READING_TIME = timedelta(minutes=15)
OFF_EXCHANGE = (None, "OTC")
ARCHIVES = "https://www.sec.gov/Archives/edgar"


class Filing(Contract):
    cik: int
    ticker: Identifier
    accession: Identifier
    accepted: Identifier
    items: tuple[Identifier, ...]
    url: Identifier


def on_exchange(company: dict[str, Any]) -> bool:
    """Whether the SEC's list names a stock exchange for this company.

    Exchanges are not listed here by name. The Texas Stock Exchange opened in 2026, and
    a fixed list left its companies out without a word.
    """
    return str(company["exchange"] or "OTC").upper() != "OTC"


class Pace:
    """Lets requests start one after another with a fixed gap, also across threads."""

    def __init__(self, gap: float = PAUSE) -> None:
        self.gap = gap
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                if now >= self._next:
                    # Counted from the real start. A late sleeper pushes the next one.
                    self._next = now + self.gap
                    return
                left = self._next - now
            time.sleep(left)


class Edgar:
    def __init__(self, contact: str | None = None, pace: Pace | None = None) -> None:
        contact = contact or os.environ.get("SEC_CONTACT", "")
        if "@" not in contact:
            raise ValueError("Set SEC_CONTACT to a name and email address.")
        self.session = requests.Session()
        self.session.headers["User-Agent"] = contact
        self.pace = pace

    def _get(self, url: str) -> requests.Response:
        for wait in (2, 10, 60, 180, None):
            if self.pace is None:
                time.sleep(PAUSE)
            else:
                self.pace.wait()
            try:
                response = self.session.get(url, timeout=30)
            except requests.RequestException:
                if wait is None:
                    raise
            else:
                if response.ok:
                    return response
                if wait is None or response.status_code not in RETRIED:
                    response.raise_for_status()
            time.sleep(wait)
        raise AssertionError("unreachable")

    def companies(self) -> list[dict[str, Any]]:
        """The SEC's ticker list, one entry per company, in its published order."""
        found: dict[int, dict[str, Any]] = {}
        rows = self._get("https://www.sec.gov/files/company_tickers.json").json()
        for row in rows.values():
            found.setdefault(row["cik_str"], row)
        return list(found.values())

    def listings(self) -> list[dict[str, Any]]:
        """Listed companies with their exchange, one entry each, main ticker first."""
        url = "https://www.sec.gov/files/company_tickers_exchange.json"
        page = self._get(url).json()
        found: dict[int, dict[str, Any]] = {}
        for values in page["data"]:
            row = dict(zip(page["fields"], values, strict=True))
            # A company can also have shares off the exchanges. Prefer a listed one.
            before = found.get(row["cik"])
            if before is None or (
                before["exchange"] in OFF_EXCHANGE
                and row["exchange"] not in OFF_EXCHANGE
            ):
                found[row["cik"]] = row
        return list(found.values())

    def facts(self, cik: int) -> dict[str, Any] | None:
        """Every number from a company's reports, or None if it never filed one."""
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
        try:
            return self._get(url).json()
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return None
            raise

    def about(self, cik: int) -> dict[str, Any]:
        """The company's own page, which names its industry."""
        return self._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()

    def filings(
        self,
        cik: int,
        ticker: str,
        form: str = "8-K",
        *,
        archive: bool = True,
        page: dict[str, Any] | None = None,
    ) -> Iterator[Filing]:
        """Every filing of one form. The first page holds at least the last year.

        Pass the page from `about` to avoid asking for it twice.
        """
        page = page or self.about(cik)
        for table, i, accession, url in self._filed(cik, (form,), page, archive):
            yield Filing(
                cik=cik,
                ticker=ticker,
                accession=accession,
                accepted=table["acceptanceDateTime"][i],
                items=tuple(x for x in table["items"][i].split(",") if x),
                url=url,
            )

    def reports(
        self, cik: int, forms: Collection[str], page: dict[str, Any]
    ) -> Iterator[dict]:
        """Every filing of these forms that names the period it reports on."""
        for table, i, accession, url in self._filed(cik, forms, page, archive=True):
            if period := table["reportDate"][i]:
                yield {
                    "accession": accession,
                    "form": table["form"][i],
                    "accepted": table["acceptanceDateTime"][i],
                    "period": period,
                    "url": url,
                }

    def lists(self, page: dict[str, Any]) -> Iterator[dict[str, list]]:
        """The columns of everything a company ever filed, newest list first."""
        yield page["filings"]["recent"]
        for file in page["filings"]["files"]:
            yield self._get(f"https://data.sec.gov/submissions/{file['name']}").json()

    def _filed(
        self, cik: int, forms: Collection[str], page: dict[str, Any], archive: bool
    ) -> Iterator[tuple[dict, int, str, str]]:
        """The place of each filing of these forms that has a main document, with its
        accession number and address."""
        for table in self.lists(page) if archive else [page["filings"]["recent"]]:
            for i, kind in enumerate(table["form"]):
                if kind not in forms or not table["primaryDocument"][i]:
                    continue
                accession = table["accessionNumber"][i]
                url = document_url(cik, accession, table["primaryDocument"][i])
                yield table, i, accession, url

    def document(self, url: str) -> str:
        return self._get(url).text

    def text(self, filing: Filing) -> str:
        return plain_text(self._get(filing.url).text)

    def _headers(self, filing: Filing) -> str:
        folder = filing.url.rsplit("/", 1)[0]
        try:
            return self._get(f"{folder}/{filing.accession}-index-headers.html").text
        except requests.HTTPError as exc:
            # The SEC also answers 403 for a file that does not exist.
            missing = (403, 404, *RETRIED)
            if exc.response is None or exc.response.status_code not in missing:
                raise
        # Some older filings have no separate page, and single pages can fail for
        # days. The full text starts with the same lines.
        return self._get(f"{folder}/{filing.accession}.txt").text

    def attachments(self, filing: Filing) -> list[tuple[str, str]]:
        """The type and file name of each document in a filing, the main one first."""
        listing = re.sub(r"(?i)</?a\b[^>]*>", "", html.unescape(self._headers(filing)))
        parts = re.findall(r"<TYPE>([^<\n]+).*?<FILENAME>([^\s<]+)", listing, re.S)
        return [(kind.strip(), name) for kind, name in parts]

    def page(self, filing: Filing, name: str) -> str:
        return self._get(f"{filing.url.rsplit('/', 1)[0]}/{name}").text

    def exhibit(self, filing: Filing, kind: str = "EX-99") -> str | None:
        """The page of the first attachment of one kind, such as a press release."""
        for found, name in self.attachments(filing):
            if found == kind or found.startswith(f"{kind}."):
                return self.page(filing, name)
        return None

    def offer_page(self, filing: Filing) -> str:
        """The offer to purchase: the longest (a)(1) attachment, else the main page."""
        parts = readable(self.attachments(filing))
        if not parts:
            raise ValueError(f"No readable document in {filing.accession}.")
        offers = [
            self.page(filing, name)
            for kind, name in parts
            if plain_kind(kind).startswith("EX-99A1")
        ]
        if offers:
            return max(offers, key=lambda page: len(plain_text(page)))
        return self.page(filing, parts[0][1])

    def amendment_text(self, filing: Filing) -> str:
        """The main page of an amendment and its press releases, as plain text."""
        parts = readable(self.attachments(filing))
        chosen = parts[:1] + [
            part
            for part in parts[1:]
            # Offer papers are (a)(1) to (a)(4). Press releases come after them.
            if re.match(r"EX-99A(?:[5-9]|1\d)", plain_kind(part[0]))
        ]
        return "\n".join(plain_text(self.page(filing, name)) for _, name in chosen)

    def header_time(self, filing: Filing) -> datetime:
        """The acceptance time printed in the filing itself, in New York time."""
        page = self._headers(filing)
        found = re.search(r"ACCEPTANCE-DATETIME(?:&gt;|>)(\d{14})", page)
        if not found:
            raise ValueError("No acceptance time in the filing header.")
        return datetime.strptime(found[1], "%Y%m%d%H%M%S").replace(tzinfo=NEW_YORK)


def index_rows(
    edgar: Edgar, year: int, quarter: int, forms: Collection[str]
) -> Iterator[dict]:
    """Every filing of some forms in a quarter, also from companies that are gone."""
    for row in named_rows(edgar, year, quarter, forms):
        del row["name"]
        yield row


def named_rows(
    edgar: Edgar, year: int, quarter: int, forms: Collection[str]
) -> Iterator[dict]:
    """The same filings, each with the company's name as the list writes it."""
    page = edgar._get(f"{ARCHIVES}/full-index/{year}/QTR{quarter}/master.gz").content
    if page[:2] == b"\x1f\x8b":
        page = gzip.decompress(page)
    for line in page.decode("latin-1").splitlines():
        parts = line.split("|")
        if len(parts) == 5 and parts[2] in forms:
            cik, company, form, filed, name = parts
            accession = name.rsplit("/", 1)[-1].removesuffix(".txt")
            yield {
                "cik": int(cik),
                "form": form,
                "filed": filed,
                "accession": accession,
                "name": company,
            }


def document_url(cik: int, accession: str, document: str) -> str:
    """The address of one document of a filing."""
    return f"{ARCHIVES}/data/{cik}/{accession.replace('-', '')}/{document}"


def readable(parts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Leave out pictures, data files and PDFs, which plain_text cannot read."""
    return [p for p in parts if p[1].lower().endswith((".htm", ".html", ".txt"))]


def plain_kind(kind: str) -> str:
    """An attachment type without spaces, dots and brackets, such as EX-99A1A."""
    return re.sub(r"[\s.()\[\]]", "", kind).upper()


def plain_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style|head|ix:header)\b.*?</\1>", " ", page)
    # Block elements end a thought even without a full stop.
    page = re.sub(r"(?i)</?(p|div|tr|li|br|h\d|table)\b[^>]*>", "\n", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page)).replace("\xa0", " ")
    lines = (re.sub(r"\s+", " ", line).strip() for line in page.splitlines())
    return "\n".join(line for line in lines if line)


def flat_text(text: str) -> str:
    """One line with plain dashes, and no full stops that do not end a sentence."""
    text = " ".join(text.split())
    text = re.sub("[\u2010-\u2015]", "-", text)
    text = re.sub(r"\$\s+", "$", text)
    text = re.sub(r" ([,.;:])", r"\1", text)
    # These full stops would otherwise look like the end of a sentence.
    text = re.sub(r"(?i)\b([ap])\.\s?m\.", r"\1m", text)
    text = re.sub(r"\bU\.\s?S\.", "US", text)
    return re.sub(r"\b(Inc|Corp|Co|Ltd|No|Mr|Ms|Dr|St)\.", r"\1", text)


def available(accepted: str) -> datetime:
    """The feed's clock is UTC. Check it against the filings with `clock_check`."""
    return datetime.fromisoformat(accepted)


def decision_session(known: datetime, sessions: Sequence[date]) -> date | None:
    """The last close before the first open that leaves time to read the filing."""
    ready = known + READING_TIME
    i = bisect_left(sessions, ready, key=lambda day: market_hours(day)[0])
    # The first open has no earlier close here, and a later one is not known yet.
    return sessions[i - 1] if 0 < i < len(sessions) else None
