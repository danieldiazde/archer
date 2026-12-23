"""Read company filings from the SEC, slowly and with a contact address."""

import html
import os
import re
import time
from bisect import bisect_left
from collections.abc import Iterator, Sequence
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

from ..sessions import market_hours
from ..strategy import Identifier, _Contract

NEW_YORK = ZoneInfo("America/New_York")
# The SEC allows ten requests per second.
PAUSE = 0.2
READING_TIME = timedelta(minutes=15)


class Filing(_Contract):
    cik: int
    ticker: Identifier
    accession: Identifier
    accepted: Identifier
    items: tuple[Identifier, ...]
    url: Identifier


class Edgar:
    def __init__(self, contact: str | None = None) -> None:
        contact = contact or os.environ.get("SEC_CONTACT", "")
        if "@" not in contact:
            raise ValueError("Set SEC_CONTACT to a name and email address.")
        self.session = requests.Session()
        self.session.headers["User-Agent"] = contact

    def _get(self, url: str) -> requests.Response:
        for wait in (2, 10, 60, None):
            time.sleep(PAUSE)
            try:
                response = self.session.get(url, timeout=30)
            except requests.RequestException:
                if wait is None:
                    raise
            else:
                if response.ok:
                    return response
                if wait is None or response.status_code not in (429, 500, 502, 503):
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

    def filings(
        self, cik: int, ticker: str, form: str = "8-K", *, archive: bool = True
    ) -> Iterator[Filing]:
        """Every filing of one form. The first page holds at least the last year."""
        base = "https://data.sec.gov/submissions/"
        page = self._get(f"{base}CIK{cik:010d}.json").json()["filings"]
        tables = [page["recent"]]
        if archive:
            tables += [self._get(base + f["name"]).json() for f in page["files"]]
        for table in tables:
            for i, kind in enumerate(table["form"]):
                if kind != form or not table["primaryDocument"][i]:
                    continue
                accession = table["accessionNumber"][i]
                folder = f"{cik}/{accession.replace('-', '')}"
                yield Filing(
                    cik=cik,
                    ticker=ticker,
                    accession=accession,
                    accepted=table["acceptanceDateTime"][i],
                    items=tuple(x for x in table["items"][i].split(",") if x),
                    url="https://www.sec.gov/Archives/edgar/data/"
                    f"{folder}/{table['primaryDocument'][i]}",
                )

    def text(self, filing: Filing) -> str:
        return plain_text(self._get(filing.url).text)

    def _headers(self, filing: Filing) -> str:
        folder = filing.url.rsplit("/", 1)[0]
        return self._get(f"{folder}/{filing.accession}-index-headers.html").text

    def exhibit(self, filing: Filing, kind: str = "EX-99") -> str | None:
        """The page of the first attachment of one kind, such as a press release."""
        listing = re.sub(r"(?i)</?a\b[^>]*>", "", html.unescape(self._headers(filing)))
        parts = re.findall(r"<TYPE>([^\s<]+).*?<FILENAME>([^\s<]+)", listing, re.S)
        for found, name in parts:
            if found == kind or found.startswith(f"{kind}."):
                return self._get(f"{filing.url.rsplit('/', 1)[0]}/{name}").text
        return None

    def header_time(self, filing: Filing) -> datetime:
        """The acceptance time printed in the filing itself, in New York time."""
        page = self._headers(filing)
        found = re.search(r"ACCEPTANCE-DATETIME(?:&gt;|>)(\d{14})", page)
        if not found:
            raise ValueError("No acceptance time in the filing header.")
        return datetime.strptime(found[1], "%Y%m%d%H%M%S").replace(tzinfo=NEW_YORK)


def plain_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style|head|ix:header)\b.*?</\1>", " ", page)
    # Block elements end a thought even without a full stop.
    page = re.sub(r"(?i)</?(p|div|tr|li|br|h\d|table)\b[^>]*>", "\n", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page)).replace("\xa0", " ")
    lines = (re.sub(r"\s+", " ", line).strip() for line in page.splitlines())
    return "\n".join(line for line in lines if line)


def available(accepted: str) -> datetime:
    """Read the clock as New York time, although the feed labels it UTC.

    If the label is right, this makes an event four or five hours later than it was.
    That can only delay a decision. The other mistake would let one see the future.
    """
    stamp = datetime.fromisoformat(accepted.removesuffix("Z"))
    return stamp.replace(tzinfo=NEW_YORK)


def decision_session(known: datetime, sessions: Sequence[date]) -> date | None:
    """The last close before the first open that leaves time to read the filing."""
    ready = known + READING_TIME
    i = bisect_left(sessions, ready, key=lambda day: market_hours(day)[0])
    # The first open has no earlier close here, and a later one is not known yet.
    return sessions[i - 1] if 0 < i < len(sessions) else None
