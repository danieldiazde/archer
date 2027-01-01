"""Do companies that rewrite their reports do worse?

The plan was fixed in docs/studies/report-changes.md before any report was compared
with a return.
"""

import gzip
import hashlib
import io
import json
import re
import threading
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Collection, Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, date, datetime
from functools import partial
from math import sqrt
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..companies.score import sector
from ..companies.table import is_fund
from . import bench, crowd, earnings
from .edgar import (
    NEW_YORK,
    Edgar,
    available,
    decision_session,
    on_exchange,
)
from .files import read_rows

FORMS = ("10-K", "10-Q")
# Publication days are those of New York.
FIRST = date(2016, 1, 1)
# A year of earlier reports, and enough sessions to know each stock's usual trading.
PRICES_FROM = date(2014, 10, 1)
# The floor of the middle trading group, in dollars traded on a usual day.
FLOOR = 10e6
# Days between the ends of the two periods that are compared.
YEAR_APART = (350, 380)
# Different words. A shorter report has no score.
TOO_SHORT = 500
# Fewer words than this is no report at all, but an empty page or a notice. The SEC's
# own notices have about 180, and the smallest of 222 real reports has 1,043.
NO_REPORT = 300
# Above this share of reports or companies without a usable page, nothing is judged.
MOST_UNREADABLE = 0.02
HOLD = 63
SOON = 21
DRAWS = 5000
WORKERS = 6
# A page that failed in this many runs is given up.
TRIES = 3
# Pages of the largest filers, to see whether their server answers at all.
KNOWN = (320193, 789019)
KNOWN_REPORTS = (
    "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/"
    "aapl-20240928.htm",
    "https://www.sec.gov/Archives/edgar/data/789019/000095017024087843/"
    "msft-20240630.htm",
)
COLUMNS = (
    "ticker",
    "cik",
    "accession",
    "earlier",
    "form",
    "accepted",
    "period",
    "at",
    "group",
    "kept",
    "alike",
    "words",
    "words_before",
    "why",
)

# What a reader cannot see. A tag that closes itself hides nothing.
_HIDDEN = re.compile(
    r"(?is)<(script|style|head|ix:header)\b[^>]*(?<!/)>.*?</\1\s*>|<!--.*?-->"
)
_NONE = r"(?<![\w-])display\s*:\s*none"
_MENTION = re.compile(r"(?i)display\s*:\s*none")
_UNSEEN = re.compile(
    r"(?i)<([a-z][a-z0-9:]*)\b(?=[^<>]*?\bstyle\s*=\s*"
    rf"""(?:"[^"<>]*?{_NONE}|'[^'<>]*?{_NONE}))[^<>]*>"""
)
_BLOCK = re.compile(
    r"(?i)</?(?:p|div|tr|td|th|li|br|h[1-6]|table|ul|ol|hr|title|center|dd|dt)\b[^>]*>"
)
# These never have a closing tag.
_EMPTY = frozenset("area br col hr img input link meta wbr".split())
_TAG = re.compile(r"<[^>]*>")
_ENTITY = re.compile(r"&#?\w+;")
_WORD = re.compile(r"[a-z]{3,}")


def collect(edgar: Edgar, root: Path, *, only: Collection[str] | None = None) -> dict:
    """Save the listed companies once. The list never changes afterwards."""
    root.mkdir(parents=True, exist_ok=True)
    path, limit = root / "companies.jsonl", root / "only.json"
    only = None if only is None else sorted(set(only))
    if path.is_file():
        if json.loads(limit.read_text()) != only:
            raise ValueError("This folder holds another list of companies.")
    else:
        listed = [c for c in edgar.listings() if on_exchange(c)]
        if only is not None:
            if unknown := set(only) - {c["ticker"] for c in listed}:
                raise ValueError(f"Not on the SEC's list: {sorted(unknown)}")
            listed = [c for c in listed if c["ticker"] in only]
        _write(limit, json.dumps(only).encode())
        rows = [{k: c[k] for k in ("cik", "ticker", "name")} for c in listed]
        _write(path, "".join(json.dumps(row) + "\n" for row in rows).encode())
    return {"companies": len(_companies(root)), "only": only}


def save_prices(
    root: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> dict:
    """Freeze the prices of every listed stock that ever traded enough."""
    tickers = [c["ticker"] for c in _companies(root)]
    # Comparing must not start on a part of the prices.
    (root / "priced.json").unlink(missing_ok=True)
    saved = earnings.save_prices(
        root, clock=clock, extra=tickers, floor=FLOOR, start=PRICES_FROM
    )
    _write(root / "priced.json", json.dumps(saved).encode())
    return saved


def words(page: str) -> Counter[str]:
    """The words that a reader of a report sees, with how often each one occurs."""
    page = _visible(_HIDDEN.sub(" ", page))
    # Old files split words with font tags, so only a block tag ends a word.
    page = _TAG.sub("", _BLOCK.sub(" ", page))
    return Counter(_WORD.findall(_ENTITY.sub(" ", page).lower()))


def _visible(page: str) -> str:
    """The page without the elements whose style hides them."""
    parts, done = [], 0
    ends: dict[str, dict[int, int]] = {}
    # Looking at every tag is slow, so only the tags around a mention are read.
    for mention in _MENTION.finditer(page):
        start = page.rfind("<", 0, mention.start())
        found = _UNSEEN.match(page, start) if start >= done else None
        if found is None:
            continue
        name = found[1].lower()
        if name in _EMPTY:
            continue
        if name not in ends:
            ends[name] = _ends(page, name)
        # An element that never closes would hide the rest of the report.
        if start not in ends[name]:
            continue
        parts.append(page[done:start])
        parts.append("<br>" if _BLOCK.match(found[0]) else "")
        done = ends[name][start]
    parts.append(page[done:])
    return "".join(parts)


def _ends(page: str, name: str) -> dict[int, int]:
    """Where each element of one name closes, by where it opens. One pass, because
    many elements that never close would otherwise each search the whole page."""
    tags = re.compile(rf"(?i)<(/?){re.escape(name)}(?![\w:-])[^<>]*?(/?)>")
    opened: list[int] = []
    ends = {}
    for tag in tags.finditer(page):
        if tag[1]:
            if opened:
                ends[opened.pop()] = tag.end()
        elif not tag[2]:
            opened.append(tag.start())
    return ends


def kept(now: Counter[str], before: Counter[str]) -> float:
    """The words that both reports use, divided by the words that either one uses."""
    if not now or not before:
        raise ValueError("A report without words cannot be compared.")
    return len(now.keys() & before.keys()) / len(now.keys() | before.keys())


def alike(now: Counter[str], before: Counter[str]) -> float:
    """The cosine of the two word counts, so that frequent words weigh more."""
    if not now or not before:
        raise ValueError("A report without words cannot be compared.")
    shared = sum(count * before[word] for word, count in now.items())
    return shared / sqrt(
        sum(n * n for n in now.values()) * sum(n * n for n in before.values())
    )


def compare(
    root: Path,
    *,
    edgar: Callable[[], Edgar],
    workers: int = WORKERS,
    until: Callable[[], bool] = lambda: False,
) -> dict:
    """Compare each company's reports and save them. Safe to stop and repeat.

    `edgar` is called once in every thread, so all its clients should share one pace.
    """
    companies = _companies(root)
    sessions, column, group = _groups(root)

    def work(sec: Edgar, company: dict, counts: dict) -> tuple[dict | None, list[str]]:
        if company["ticker"] not in column:
            return company | {"note": "no prices", "sic": None, "reports": []}, []
        stock = group[:, column[company["ticker"]]]
        return _company(sec, company, sessions, stock, counts, until)

    visit(
        root,
        [c for c in companies if _left(root, c, column)],
        work,
        partial(_save, root),
        edgar=edgar,
        workers=workers,
        until=until,
    )
    left = sum(_left(root, c, column) for c in companies)
    rows = table(root)
    return {
        "companies": len(companies),
        "finished": len(companies) - left,
        "left": left,
        "reports": len(rows),
        "scored": int(rows["why"].isna().sum()),
    }


def visit(
    root: Path,
    companies: list[dict],
    work: Callable[[Edgar, dict, dict], tuple[dict | None, list[str]]],
    save: Callable[[dict], None],
    *,
    edgar: Callable[[], Edgar],
    workers: int,
    until: Callable[[], bool],
) -> None:
    """Do the work for every company, several at once, and save what is finished.

    `work` gets the counts of earlier failures. It returns a company's file, or None if
    it is unfinished, and the pages that failed.
    """
    (root / "reports").mkdir(exist_ok=True)
    path = root / "failures.json"
    counts = json.loads(path.read_text()) if path.is_file() else {}
    local = threading.local()

    def one(company: dict) -> tuple[dict | None, list[str]]:
        if not hasattr(local, "edgar"):
            local.edgar = edgar()
        return work(local.edgar, company, counts)

    waiting = iter(companies)
    running: set = set()
    failed: list[str] = []
    stopped, down, error = False, False, None
    # Companies with a page that is given up now, saved only if the SEC is not down.
    held: list[dict] = []
    with ThreadPoolExecutor(workers) as pool:
        while True:
            while len(running) < workers and not stopped:
                company = next(waiting, None)
                if company is None or until():
                    stopped = True
                else:
                    running.add(pool.submit(one, company))
            if not running:
                break
            done, running = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                if problem := future.exception():
                    if isinstance(problem, _Down):
                        down = True
                    else:
                        error = error or problem
                    stopped = True
                    continue
                found, keys = future.result()
                failed += keys
                if found and keys:
                    held.append(found)
                elif found:
                    save(found)
    if error:
        raise error
    if down:
        raise RuntimeError("The SEC does not answer.")
    if failed:
        for key in set(failed):
            counts[key] = counts.get(key, 0) + 1
        _write(path, json.dumps(counts, sort_keys=True).encode())
    for found in held:
        save(found)


class _Stuck(Exception):
    """A page still failed after all repeats, so the company waits for another run."""


class _Unreadable(Exception):
    """A page came, but it does not hold what it should."""


class _Down(Exception):
    """Other pages of the SEC fail too, so the failure says nothing about one page."""


def _check_server(edgar: Edgar, key: str, url: str | None) -> None:
    """Ask for a page that surely exists, of the same kind as the one that failed."""
    try:
        # Company pages are on data.sec.gov, reports in the archive of www.sec.gov.
        # Either can fail while the other works.
        if key.startswith("cik:"):
            edgar.about(next(cik for cik in KNOWN if f"cik:{cik}" != key))["filings"]
            return
        page = edgar.document(next(known for known in KNOWN_REPORTS if known != url))
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        raise _Down from exc
    # A notice can come with status 200.
    if len(words(page)) < NO_REPORT:
        raise _Down


def _load(
    edgar: Edgar,
    ask: Callable,
    key: str,
    counts: dict,
    failed: list[str],
    url: str | None = None,
) -> tuple[object, str | None]:
    """The answer to one request, or why there will never be one."""
    if counts.get(key, 0) >= TRIES:
        return None, "does not load"
    try:
        return ask(), None
    except requests.RequestException as exc:
        if getattr(exc.response, "status_code", None) == 404:
            return None, "not found"
        problem = exc
    except _Unreadable as exc:
        problem = exc
    _check_server(edgar, key, url)
    failed.append(key)
    if counts.get(key, 0) + 1 >= TRIES:
        return None, "does not load"
    raise _Stuck from problem


@contextmanager
def _reading() -> Iterator[None]:
    """Turn what a page of an unexpected shape raises into a failed page."""
    try:
        yield
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise _Unreadable from exc


def _words_of(edgar: Edgar, url: str) -> Counter[str]:
    found = words(edgar.document(url))
    if len(found) < NO_REPORT:
        raise _Unreadable(url)
    return found


def _pages(
    edgar: Edgar, company: dict, forms: Collection[str] = FORMS
) -> tuple[str | None, list[dict] | None]:
    """A company's industry code and reports, or no reports for a fund."""
    with _reading():
        page = edgar.about(company["cik"])
        _, sic = page["filings"], page.get("sic")
    if is_fund(company["name"], sic):
        return sic, None
    with _reading():
        reports = list(edgar.reports(company["cik"], forms, page))
        for report in reports:
            _published(report), date.fromisoformat(report["period"])
    return sic, reports


def _company(
    edgar: Edgar,
    company: dict,
    sessions: tuple[date, ...],
    group: np.ndarray,
    counts: dict,
    until: Callable[[], bool],
) -> tuple[dict | None, list[str]]:
    """One company's file, or None if it is unfinished, and the pages that failed."""
    key, failed = f"cik:{company['cik']}", []
    try:
        ask = partial(_pages, edgar, company)
        found, problem = _load(edgar, ask, key, counts, failed)
        if problem:
            return company | {"note": problem, "sic": None, "reports": []}, failed
        sic, reports = found
        if reports is None:
            return company | {"note": "fund", "sic": sic, "reports": []}, failed
        rows = _compared(edgar, reports, sessions, group, counts, failed, until)
    except _Stuck:
        return None, failed
    return company | {"note": None, "sic": sic, "reports": rows}, failed


def _published(report: dict) -> datetime:
    return available(report["accepted"])


def _first_filings(reports: list[dict]) -> list[dict]:
    """In order of publication, without a second report of a period and form."""
    found: dict[tuple, dict] = {}
    for report in sorted(reports, key=lambda r: (_published(r), r["accession"])):
        found.setdefault((report["form"], report["period"]), report)
    return list(found.values())


def _earlier(report: dict, reports: list[dict]) -> dict | None:
    """The report of the same form for the period that ended about a year before."""
    end = date.fromisoformat(report["period"])
    low, high = YEAR_APART
    found = []
    for other in reports:
        apart = (end - date.fromisoformat(other["period"])).days
        if (
            other["form"] == report["form"]
            and low <= apart <= high
            and _published(other) < _published(report)
        ):
            found.append((abs(apart - 365), apart, other["accession"], other))
    return min(found)[-1] if found else None


def _moment(accepted: str, sessions: tuple[date, ...]) -> int | None:
    """The row of the last close before the stock is bought, one session after the
    first open that left time to read."""
    day = decision_session(available(accepted), sessions)
    return None if day is None else bisect_left(sessions, day) + 1


def _compared(
    edgar: Edgar,
    reports: list[dict],
    sessions: tuple[date, ...],
    group: np.ndarray,
    counts: dict,
    failed: list[str],
    until: Callable[[], bool],
) -> list[dict]:
    """One row for every report published from 2016 on."""
    reports = _first_filings(reports)
    rows, pairs = [], []
    for report in reports:
        if _published(report).astimezone(NEW_YORK).date() < FIRST:
            continue
        before = _earlier(report, reports)
        at = _moment(report["accepted"], sessions)
        row = {
            "accession": report["accession"],
            "earlier": before["accession"] if before else None,
            "form": report["form"],
            "accepted": report["accepted"],
            "period": report["period"],
            "at": None,
            "group": None,
            "kept": None,
            "alike": None,
            "words": None,
            "words_before": None,
            "why": None,
        }
        rows.append(row)
        if at is None:
            row["why"] = "not over yet"
            continue
        number = int(group[at])
        row["at"] = str(sessions[at])
        row["group"] = earnings.TIERS[number][0] if number >= 0 else None
        if number < 0 or earnings.TIERS[number][1] < FLOOR:
            row["why"] = "small stock"
        elif before is None:
            row["why"] = "no report a year earlier"
        else:
            pairs.append((row, before, report))

    # Word counts are large. Each is kept only while a later pair still needs it.
    uses = Counter(r["accession"] for _, *pair in pairs for r in pair)
    held: dict[str, Counter | None] = {}
    stuck = False
    for row, before, now in pairs:
        for report in (before, now):
            key = report["accession"]
            if key not in held:
                url = report["url"]
                ask = partial(_words_of, edgar, url)
                # Every bad page gets its count in the same run. One page a run
                # would take three runs for each.
                bad = len(failed)
                try:
                    held[key], _ = _load(edgar, ask, key, counts, failed, url)
                except _Stuck:
                    held[key], stuck = None, True
                # A failed page can cost minutes of repeats, and a run that is killed
                # for taking too long would lose all its counts.
                if len(failed) > bad and until():
                    raise _Stuck
        old, new = held[before["accession"]], held[now["accession"]]
        if old is None or new is None:
            row["why"] = "does not load"
        else:
            row["words"], row["words_before"] = len(new), len(old)
            if min(len(new), len(old)) < TOO_SHORT:
                row["why"] = "too short"
            else:
                row["kept"], row["alike"] = kept(new, old), alike(new, old)
        for report in (before, now):
            uses[report["accession"]] -= 1
            if not uses[report["accession"]]:
                del held[report["accession"]]
    if stuck:
        raise _Stuck
    return rows


def _write(path: Path, content: bytes) -> None:
    """Replace a file in one step, so that a stopped run leaves no half of it."""
    part = path.with_name(f"{path.name}.part")
    part.write_bytes(content)
    part.replace(path)


def _companies(root: Path) -> list[dict]:
    path = root / "companies.jsonl"
    if not path.is_file():
        raise ValueError("Run changes-collect first.")
    return read_rows(path)


def _file(root: Path, company: dict) -> Path:
    return root / "reports" / f"{company['cik']}.json"


def _save(root: Path, company: dict) -> None:
    _write(_file(root, company), json.dumps(company).encode())


def _left(root: Path, company: dict, priced: Collection[str]) -> bool:
    path = _file(root, company)
    if not path.is_file():
        return True
    # A later download can bring prices that were missing.
    found = json.loads(path.read_text())
    return found["note"] == "no prices" and company["ticker"] in priced


def _price_files(root: Path) -> list[Path]:
    if not (root / "priced.json").is_file():
        raise ValueError("Run changes-prices to its end first.")
    return sorted((root / "prices").glob("*.csv"))


def _priced(root: Path) -> set[str]:
    """The stocks with prices. The market is not one of the companies, though the SEC
    lists it."""
    return {path.stem for path in _price_files(root)} - {earnings.MARKET}


def _frames(root: Path) -> dict[str, pd.DataFrame]:
    columns = [*earnings.PRICES, "Volume"]
    frames = {}
    for path in _price_files(root):
        read = pd.read_csv(path, index_col=0, parse_dates=True)
        # Thousands of files as read would take gigabytes. One block each is small.
        values = read[columns].to_numpy(dtype=float)
        frames[path.stem] = pd.DataFrame(values, index=read.index, columns=columns)
    return frames


def _sessions(root: Path) -> tuple[date, ...]:
    return earnings.frozen_sessions(root, PRICES_FROM)


def _groups(
    root: Path, start: date = PRICES_FROM
) -> tuple[tuple[date, ...], dict[str, int], np.ndarray]:
    """The trading group of every stock in every session, computed once."""
    sessions = earnings.frozen_sessions(root, start)
    names = sorted(_priced(root))
    path = root / "groups.npz"
    if path.is_file():
        with np.load(path) as saved:
            if saved["names"].tolist() == names and saved["sessions"].tolist() == [
                str(day) for day in sessions
            ]:
                return sessions, _columns(names), saved["group"]
    data = crowd.panels(_frames(root), pd.DatetimeIndex(sessions))
    group = crowd.groups(data["dollars"]).astype(np.int8)
    content = io.BytesIO()
    np.savez_compressed(
        content,
        names=np.array(names),
        sessions=np.array([str(day) for day in sessions]),
        group=group,
    )
    _write(path, content.getvalue())
    return sessions, _columns(names), group


def _columns(names: list[str]) -> dict[str, int]:
    return {name: i for i, name in enumerate(names)}


def table(root: Path) -> pd.DataFrame:
    """Every report of every finished company, one row each."""
    rows = []
    for company in _companies(root):
        path = _file(root, company)
        if path.is_file():
            found = json.loads(path.read_text())
            own = {"ticker": company["ticker"], "cik": company["cik"]}
            rows += [own | row for row in found["reports"]]
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    return frame.astype(
        {"kept": float, "alike": float, "words": "Int64", "words_before": "Int64"}
    )


def _places(reports: pd.DataFrame, column: str) -> pd.Series:
    """Each report's place within its form and quarter, from 0 to 1."""
    cells = reports.groupby(["form", "quarter"])[column]
    return (cells.rank() - 0.5) / cells.transform("count")


def _signals(reports: pd.DataFrame, column: str) -> pd.DataFrame:
    """What the common test wants. Of two reports of a stock at one moment, the one
    with the later period counts."""
    chosen = reports.sort_values("period", kind="stable").drop_duplicates(
        ["ticker", "at"], keep="last"
    )
    return pd.DataFrame(
        {
            "ticker": chosen["ticker"].to_numpy(),
            "at": chosen["at"].to_numpy(dtype=np.int64),
            "score": chosen[column].to_numpy(dtype=float),
        }
    )


def _verdict(main: dict, *others: dict) -> str:
    """The common test's verdict, with what the plan asks of a pass on top."""
    verdict = main["verdict"]
    if verdict == "too few events":
        return "inconclusive"
    if verdict == "pass" and not all((j["main_bp"] or 0) > 0 for j in others):
        return "inconclusive"
    return verdict


def _unreadable(rows: pd.DataFrame, found: list[dict], priced: set[str]) -> dict:
    """How many reports and companies lack a usable page. With too many of them the
    study would be measured on nothing, so it raises. No return is looked at."""
    wanted = rows[rows["group"].isin(["large", "middle"]) & rows["earlier"].notna()]
    reports = int(wanted["why"].isin(["too short", "does not load"]).sum())
    if reports > MOST_UNREADABLE * len(wanted):
        raise ValueError(
            f"Not measured: {reports:,} of {len(wanted):,} reports have no usable text."
        )
    listed = [c for c in found if c["ticker"] in priced]
    companies = sum(c["note"] in ("does not load", "not found") for c in listed)
    if companies > MOST_UNREADABLE * len(listed):
        raise ValueError(
            f"Not measured: {companies:,} of {len(listed):,} companies have no usable "
            "page."
        )
    return {
        "reports": reports,
        "of_reports": len(wanted),
        "companies": companies,
        "of_companies": len(listed),
    }


def measure(root: Path) -> dict:
    """Judge the study once. A second call returns the saved result."""
    companies = _companies(root)
    prices, priced = _price_files(root), _priced(root)
    if left := sum(_left(root, c, priced) for c in companies):
        raise ValueError(f"Not measured: {left} companies are left.")
    files = [_file(root, c) for c in companies]
    digest = hashlib.sha256()
    for path in (root / "companies.jsonl", root / "through.txt", *files, *prices):
        digest.update(path.name.encode() + path.read_bytes())
    inputs = digest.hexdigest()
    result = root / "result.json"
    if result.is_file():
        report = json.loads(result.read_text())
        if report["inputs"] != inputs:
            raise ValueError("The inputs changed after the study was measured.")
        return report

    found = [json.loads(path.read_text()) for path in files]
    rows = table(root)
    unreadable = _unreadable(rows, found, priced)
    sessions = _sessions(root)
    index = pd.DatetimeIndex(sessions)
    frames = _frames(root)
    data = crowd.panels(frames, index)
    # The folder holds only those small stocks that traded more in another year, so
    # they would be a choice made with hindsight. Funds are not similar companies.
    funds = np.isin(data["names"], [c["ticker"] for c in found if c["note"] == "fund"])
    data["dollars"] = np.where(
        (data["dollars"] >= FLOOR) & ~funds, data["dollars"], np.nan
    )
    sectors = {c["ticker"]: sector(c["sic"]) for c in found}
    similar = bench.neutral(data, frames, index, sectors)

    scored = rows[rows["why"].isna()].copy()
    at = index.get_indexer(pd.to_datetime(scored["at"]))
    if (at < 0).any():
        raise ValueError("A report has a day that the prices do not know.")
    scored["at"] = at
    over = scored[scored["at"] + HOLD < len(index)].copy()
    over["quarter"] = index[over["at"].to_numpy()].to_period("Q")
    for column in ("kept", "alike"):
        over[f"{column}_place"] = _places(over, column)
    published = [available(a).astimezone(NEW_YORK).date() for a in over["accepted"]]
    early = np.array([day < earnings.SPLIT for day in published], dtype=bool)

    def judge(
        chosen: pd.DataFrame,
        numbers: dict = similar,
        horizon: int = HOLD,
        column: str = "kept_place",
    ) -> dict:
        plan = bench.Plan("ranking", horizon=horizon)
        signals = _signals(chosen, column)
        return bench.judge(signals, numbers, index, plan, draws=DRAWS)

    main = judge(over)
    plain = judge(over, data)
    before, since = judge(over[early]), judge(over[~early])
    years: dict[str, dict] = {}
    year = [available(a).astimezone(NEW_YORK).year for a in scored["accepted"]]
    for (form, when), values in scored.groupby(["form", pd.Series(year, scored.index)])[
        "kept"
    ]:
        years.setdefault(form, {})[str(when)] = round(float(values.median()), 4)
    report = {
        "published_from": str(FIRST),
        "first_report": str(min(published)) if published else None,
        "last_report": str(max(published)) if published else None,
        "prices_through": str(sessions[-1]),
        "inputs": inputs,
        "companies": len(companies),
        "company_notes": dict(Counter(c["note"] for c in found if c["note"])),
        "reports": len(rows),
        "scored": len(scored),
        "scored_but_not_over": len(scored) - len(over),
        "unreadable": unreadable,
        "reasons": dict(Counter(rows["why"].dropna())),
        "median_kept": years,
        "tries": bench.ATTEMPTS,
        "lucky_chance": round(bench.lucky_chance(bench.ATTEMPTS), 4),
        "verdict": _verdict(main, plain, before, since),
        "main": main,
        "plain": plain,
        "before_2021": before,
        "from_2021": since,
        "secondary": {
            "annual": judge(over[over["form"] == "10-K"]),
            "quarterly": judge(over[over["form"] == "10-Q"]),
            f"{SOON}_sessions": judge(over, horizon=SOON),
            "alike": judge(over, column="alike_place"),
        },
    }
    content = gzip.compress(rows.to_csv(index=False).encode(), mtime=0)
    _write(root / "reports.csv.gz", content)
    # The result is written last. Its presence means that the study is measured.
    _write(result, (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return report
