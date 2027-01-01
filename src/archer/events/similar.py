"""Do stocks follow when the companies most like them have just moved?

The plan was fixed in docs/studies/similar-companies.md before any report or price was
collected.
"""

import gzip
import hashlib
import html
import json
import lzma
import re
import warnings
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection
from datetime import date, datetime, timedelta
from functools import partial
from math import ceil
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse

from ..companies.score import sector
from ..sessions import market_hours
from . import bench, crowd, earnings, fair
from .changes import (
    _BLOCK,
    _HIDDEN,
    _TAG,
    _WORD,
    NO_REPORT,
    WORKERS,
    _companies,
    _file,
    _first_filings,
    _groups,
    _load,
    _pages,
    _published,
    _save,
    _Stuck,
    _Unreadable,
    _visible,
    _write,
    visit,
)
from .edgar import NEW_YORK, Edgar, on_exchange
from .foreign import (
    _refuse_lost_companies,
    _with_returns,
    month_ends,
    past_month,
    verdict,
)
from .listings import BLANK_CHECK

FORMS = ("10-K",)
PRICES_FROM = date(2011, 1, 3)
REPORTS_FROM = date(2012, 1, 1)
FIRST_MAP = date(2012, 12, 1)
FIRST = date(2013, 1, 1)
# The closest study ends here. What follows is opened only behind the first gate.
UNSEEN_FROM = date(2022, 1, 1)
# Splits the unseen years for the second question.
HALFWAY = date(2024, 7, 1)
HOLD, LONGER, SOONER = 21, 63, 5
# A report counts until this long after it came out, if no newer one replaced it.
OLDEST = timedelta(days=460)
# Different words. A shorter part is a table of contents or a list of page numbers.
LEAST_WORDS = 200
# A word that more of the companies use says nothing about what one of them does.
COMMON = 0.25
LINKED = 0.01
LEAST_LINKED = 3
FEWEST_COMPANIES, FEWEST_A_MONTH = 4000, 500
MOST_UNREADABLE, MOST_WITHOUT_PART = 0.02, 0.15
DRAWS = 5000
UNLOADED = ("does not load", "not found")
# These describe no business of their own.
LEFT_OUT = ("fund", "blank check")

# "Item 1" but not "Item 10" or "Item 1A", at the start of a line. Then the next item.
_LEAD = r"(?m)^[^\w\n]*(?:part\W{1,9}i\W{1,9})?"
_START = re.compile(_LEAD + r"items?\W{0,20}(?:1|i)(?!\w)(?![^\w\n]{0,3}[abc]\b)")
_END = re.compile(
    _LEAD + r"(?:items?\W{0,20}(?:1[^\w\n]{0,3}[abc]|2|3)\b|risk factors[^\w\n]*$)"
)
# A prospectus has no numbered items.
_BUSINESS = re.compile(r"(?m)^[^\w\n]*(?:our )?business[^\w\n]*$")
_MANAGEMENT = re.compile(r"(?m)^[^\w\n]*(?:our )?management[^\w\n]*$")


# Reading.


def description(page: str, start=_START, end=_END) -> set[str]:
    """The words of the part "Business", or none if the report has no such part."""
    text = _visible(_HIDDEN.sub(" ", page))
    text = _TAG.sub("", _BLOCK.sub("\n", text))
    text = html.unescape(text).replace("\xa0", " ").lower()
    ends = [found.start() for found in end.finditer(text)]
    for found in start.finditer(text):
        # The heading itself may name both items, as in "Items 1 and 2".
        at = bisect_left(ends, found.end())
        if at < len(ends):
            words = set(_WORD.findall(text[found.start() : ends[at]]))
            # The table of contents has the same headings with little between them.
            # Later mentions of the item no longer matter.
            if len(words) >= LEAST_WORDS:
                return words
    return set()


def newcomer(page: str) -> set[str]:
    """The same from the prospectus of a company that comes to the stock market."""
    return description(page, _BUSINESS, _MANAGEMENT)


def collect(edgar: Edgar, root: Path, *, only: Collection[str] | None = None) -> dict:
    """Save the listed companies once. The list never changes afterwards."""
    root.mkdir(parents=True, exist_ok=True)
    asked = None if only is None else sorted(set(only))
    done = root / "coverage.json"
    if done.is_file():
        report = json.loads(done.read_text())
        if report["only"] != asked:
            raise ValueError("This folder holds a collection with other limits.")
        return report
    # Two companies under one ticker would share its prices. The first one counts.
    rows: dict[str, dict] = {}
    for company in filter(on_exchange, edgar.listings()):
        row = {key: company[key] for key in ("cik", "ticker", "name")}
        rows.setdefault(company["ticker"], row)
    if asked is not None:
        if missing := set(asked) - rows.keys():
            raise ValueError(f"Not on the SEC's list: {sorted(missing)}")
        rows = {ticker: rows[ticker] for ticker in asked}
    elif len(rows) < FEWEST_COMPANIES:
        raise ValueError(f"The SEC lists only {len(rows):,} companies.")
    text = "".join(json.dumps(row) + "\n" for row in rows.values())
    _write(root / "companies.jsonl", text.encode())
    report = {"companies": len(rows), "only": asked}
    _write(done, (json.dumps(report, indent=2) + "\n").encode())
    return report


save_prices = partial(fair.save_prices, start=PRICES_FROM)


def quarter_ends(index: pd.DatetimeIndex) -> list[int]:
    """The rows of the sessions after whose close a new map is drawn."""
    first = pd.Timestamp(FIRST_MAP)
    ends = month_ends(index)
    return [int(at) for at in ends if index[at] >= first and index[at].month % 3 == 0]


def wanted(reports: list[dict], closes: list[datetime], traded: np.ndarray) -> list:
    """The annual reports that are the newest one at the close of a quarter in which
    the stock trades enough."""
    ordered = _first_filings(reports)
    times = [_published(report) for report in ordered]
    counted = set()
    for close, enough in zip(closes, traded, strict=True):
        newest = bisect_right(times, close) - 1
        if enough and newest >= 0 and close - times[newest] <= OLDEST:
            counted.add(newest)
    return [
        ordered[i]
        for i in sorted(counted)
        if times[i].astimezone(NEW_YORK).date() >= REPORTS_FROM
    ]


def read(
    root: Path,
    *,
    edgar: Callable[[], Edgar],
    workers: int = WORKERS,
    until: Callable[[], bool] = lambda: False,
) -> dict:
    """Save the words of every description. Safe to stop and repeat.

    `edgar` is called once in every thread, so all its clients should share one pace.
    """
    sessions, column, group = _groups(root, PRICES_FROM)
    ends = quarter_ends(pd.DatetimeIndex(sessions))
    closes = [market_hours(sessions[at])[1] for at in ends]
    companies = [c for c in _companies(root) if c["ticker"] in column]

    def work(sec: Edgar, company: dict, counts: dict) -> tuple[dict | None, list[str]]:
        traded = group[ends, column[company["ticker"]]] >= 0
        return _company(sec, company, closes, traded, counts, until)

    def left() -> list[dict]:
        return [c for c in companies if not _file(root, c).is_file()]

    visit(
        root,
        left(),
        work,
        partial(_save, root),
        edgar=edgar,
        workers=workers,
        until=until,
    )
    return {"companies": len(companies), "left": len(left())}


def _company(
    edgar: Edgar,
    company: dict,
    closes: list[datetime],
    traded: np.ndarray,
    counts: dict,
    until: Callable[[], bool],
) -> tuple[dict | None, list[str]]:
    """One company's file, or None if it is unfinished, and the pages that failed."""
    failed: list[str] = []
    ask = partial(_pages, edgar, company, FORMS)
    rows, stuck = [], False
    try:
        found, problem = _load(edgar, ask, f"cik:{company['cik']}", counts, failed)
        if problem:
            return company | {"note": problem, "sic": None, "reports": []}, failed
        sic, reports = found
        if reports is None or str(sic) == BLANK_CHECK:
            note = "fund" if reports is None else "blank check"
            return company | {"note": note, "sic": sic, "reports": []}, failed
        for report in wanted(reports, closes, traded):
            key, url = report["accession"], report["url"]
            bad = len(failed)
            try:
                ask = partial(_described, edgar, url)
                words, problem = _load(edgar, ask, key, counts, failed, url)
            except _Stuck:
                # Every bad page gets its count in the same run.
                words, problem, stuck = None, None, True
            # A failed page can cost minutes of repeats.
            if len(failed) > bad and until():
                return None, failed
            rows.append(
                {
                    "accession": key,
                    "published": _published(report).isoformat(),
                    "words": " ".join(sorted(words or ())),
                    "why": problem or (None if words else "no description"),
                }
            )
    except _Stuck:
        return None, failed
    if stuck:
        return None, failed
    return company | {"note": None, "sic": sic, "reports": rows}, failed


def _described(edgar: Edgar, url: str) -> set[str]:
    page = edgar.document(url)
    # An empty page or a notice is not a report without a description.
    if len(set(_WORD.findall(_TAG.sub(" ", page.lower())))) < NO_REPORT:
        raise _Unreadable(url)
    return description(page)


def keep_reports(root: Path) -> Path:
    """Put the words of all reports into one small file, so that a later test of the
    same map reads no report again. It holds one line for each company's file."""
    path = root / "reports.jsonl.xz"
    part = path.with_name(f"{path.name}.part")
    # Reports of one company repeat most words, which packs them to a tenth.
    with lzma.open(part, "wb", preset=6) as out:
        for company in _companies(root):
            file = _file(root, company)
            if file.is_file():
                out.write(file.read_bytes().strip() + b"\n")
    part.replace(path)
    return path


# The map.


def numbered(words: Collection[str], numbers: dict[str, int]) -> np.ndarray:
    """Different words as numbers, which are smaller and faster. New ones get the next
    number."""
    codes = [numbers.setdefault(word, len(numbers)) for word in sorted(set(words))]
    return np.array(codes, dtype=np.int32)


def likeness(texts: list[np.ndarray]) -> np.ndarray:
    """How alike every two descriptions are, from 0 to 1: the words that both use,
    divided by the root of the product of how many each one uses."""
    codes, _ = pd.factorize(np.concatenate(texts))
    rows = np.repeat(np.arange(len(texts)), [len(x) for x in texts])
    used = np.bincount(codes)
    keep = ((used >= 2) & (used <= COMMON * len(texts)))[codes]
    ones = np.ones(keep.sum(), dtype=np.float32)
    table = sparse.csr_matrix(
        (ones, (rows[keep], codes[keep])), shape=(len(texts), len(used))
    )
    size = np.sqrt(np.asarray(table.sum(axis=1), dtype=np.float32).ravel())
    with np.errstate(invalid="ignore", divide="ignore"):
        alike = (table @ table.T).toarray() / np.outer(size, size)
    return np.nan_to_num(alike, posinf=0.0)


def _beyond(alike: np.ndarray) -> np.ndarray:
    """Likeness beyond what the other company usually reaches. Long descriptions share
    some words with everyone and would otherwise be on every list."""
    return alike - np.nan_to_num(np.nanmedian(alike, axis=0))


def links(texts: list[np.ndarray], reports: list[str]) -> np.ndarray:
    """For each company, which ones are among the 1% that are most like it."""
    alike = likeness(texts)
    # Companies that file one report together describe themselves in the same words.
    # This leaves out the company itself too.
    one = pd.factorize(np.array(reports))[0]
    alike[one[:, None] == one[None, :]] = np.nan
    if len(texts) <= LEAST_LINKED:
        return np.zeros(alike.shape, dtype=bool)
    with warnings.catch_warnings():
        # Where all file one report together, there is nothing to compare.
        warnings.simplefilter("ignore", RuntimeWarning)
        beyond = _beyond(alike)
    beyond[~(alike > 0)] = -np.inf
    count = max(LEAST_LINKED, ceil(round(LINKED * (len(texts) - 1), 6)))
    least = np.partition(beyond, -count, axis=1)[:, -count][:, None]
    return (beyond >= least) & np.isfinite(beyond)


def _on_the_map(
    companies: list[dict], at: int, group: np.ndarray, column: dict[str, int], day
) -> list[tuple[dict, dict]]:
    """Each company that trades enough, with the report that counts at this close, if
    it has a description."""
    close = market_hours(day)[1]
    found = []
    for company in companies:
        if group[at, column[company["ticker"]]] < 0:
            continue
        newest = bisect_right(company["times"], close) - 1
        if newest < 0 or close - company["times"][newest] > OLDEST:
            continue
        report = company["reports"][newest]
        if len(report["words"]):
            found.append((company, report))
    return found


def _mean_of(linked: np.ndarray, moved: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """What each company's linked companies earned on average, and how many count."""
    known = np.isfinite(moved)
    count = linked[:, known].sum(axis=1)
    total = linked[:, known] @ moved[known]
    enough = count >= LEAST_LINKED
    return np.where(enough, total / np.maximum(count, 1), np.nan), count


def signals(
    companies: list[dict],
    earned: np.ndarray,
    group: np.ndarray,
    column: dict[str, int],
    index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """One row per company and month end, from what was public at that close.

    `earned` holds what every stock earned in the 21 sessions up to each close.
    """
    ends, months = quarter_ends(index), month_ends(index)
    parts = []
    for at, following in zip(ends, [*ends[1:], len(index)], strict=True):
        mapped = _on_the_map(companies, at, group, column, index[at].date())
        if not mapped:
            continue
        linked = links(
            [report["words"] for _, report in mapped],
            [report["accession"] for _, report in mapped],
        )
        sectors = np.array([company["sector"] for company, _ in mapped])
        elsewhere = linked & (sectors[:, None] != sectors[None, :])
        names = [company["ticker"] for company, _ in mapped]
        columns = [column[name] for name in names]
        for month in months[(months >= at) & (months < following)]:
            if index[month] < pd.Timestamp(FIRST):
                continue
            moved = np.where(group[month, columns] >= 0, earned[month, columns], np.nan)
            score, count = _mean_of(linked, moved)
            other, _ = _mean_of(elsewhere, moved)
            table = {"ticker": names, "at": int(month), "score": score}
            parts.append(pd.DataFrame(table | {"elsewhere": other, "linked": count}))
    if not parts:
        raise ValueError("No map could be drawn.")
    found = pd.concat(parts, ignore_index=True)
    return found[found["score"].notna()].reset_index(drop=True)


# Judging.


def _described_companies(root: Path, digest, numbers: dict[str, int]) -> list[dict]:
    """Every company with prices and the numbers of the words of its reports, or an
    error if too much is missing."""
    paths = {path.stem for path in fair.price_files(root)}
    companies, reports = [], []
    for company in _companies(root):
        if company["ticker"] not in paths - {earnings.MARKET}:
            continue
        path = _file(root, company)
        if not path.is_file():
            raise ValueError("Run similar-read to its end first.")
        content = path.read_bytes()
        digest.update(content)
        row = json.loads(content)
        row["times"] = [datetime.fromisoformat(r["published"]) for r in row["reports"]]
        row["sector"] = sector(row["sic"])
        for report in row["reports"]:
            report["words"] = numbered(report["words"].split(), numbers)
        companies.append(row)
        reports += row["reports"]
    lost = sum(row["note"] in UNLOADED for row in companies)
    if lost > MOST_UNREADABLE * len(companies):
        raise ValueError(f"{lost:,} of {len(companies):,} companies do not load.")
    lost = sum(row["why"] in UNLOADED for row in reports)
    if lost > MOST_UNREADABLE * len(reports):
        raise ValueError(f"{lost:,} of {len(reports):,} reports do not load.")
    without = sum(row["why"] == "no description" for row in reports)
    if without > MOST_WITHOUT_PART * len(reports):
        raise ValueError(f"{without:,} of {len(reports):,} reports describe nothing.")
    return companies


def _keep_map(
    root: Path, mapped: list[tuple[dict, dict]], numbers: dict[str, int], day: date
) -> None:
    """Save the last map, so that a new company can be put on it later."""
    names = list(numbers)
    rows = [
        {key: company[key] for key in ("ticker", "name", "sector")}
        | {"words": " ".join(names[code] for code in report["words"])}
        for company, report in mapped
    ]
    text = json.dumps({"day": str(day), "companies": rows})
    _write(root / "map.json.gz", gzip.compress(text.encode(), mtime=0))


def _shape(mapped: list[tuple[dict, dict]]) -> dict:
    """What the map looks like, to see whether a few companies or long texts rule it."""
    linked = links(
        [report["words"] for _, report in mapped],
        [report["accession"] for _, report in mapped],
    )
    sectors = np.array([company["sector"] for company, _ in mapped])
    same = linked & (sectors[:, None] == sectors[None, :])
    words = [len(report["words"]) for _, report in mapped]
    return {
        "companies": len(mapped),
        "links_within_an_industry": round(float(same.sum() / max(1, linked.sum())), 3),
        "most_often_linked": int(linked.sum(axis=0).max()),
        "words": [int(x) for x in np.quantile(words, (0.05, 0.5, 0.95))],
    }


def nearest(path: Path, words: Collection[str], top: int) -> tuple[str, list[dict]]:
    """The day of a saved map, and the companies on it that describe themselves most
    like a new one."""
    saved = json.loads(gzip.decompress(path.read_bytes()))
    rows = saved["companies"]
    numbers: dict[str, int] = {}
    texts = [numbered(row["words"].split(), numbers) for row in rows]
    table = likeness([*texts, numbered(words, numbers)])
    np.fill_diagonal(table, np.nan)
    alike = table[-1, :-1]
    best = np.argsort(-_beyond(table)[-1, :-1], kind="stable")[:top]
    return saved["day"], [
        {key: rows[i][key] for key in ("ticker", "name", "sector")}
        | {"alike": round(float(alike[i]), 3)}
        for i in best
        if alike[i] > 0
    ]


def measure(root: Path) -> dict:
    """Judge the study once. A second call returns the saved result."""
    digest = hashlib.sha256()
    for name in ("companies.jsonl", "through.txt"):
        digest.update((root / name).read_bytes())
    numbers: dict[str, int] = {}
    companies = _described_companies(root, digest, numbers)
    frames = fair.load(fair.price_files(root), PRICES_FROM, date.max, digest)
    inputs = digest.hexdigest()
    result = root / "result.json"
    if result.is_file():
        report = json.loads(result.read_text())
        if report["inputs"] != inputs:
            raise ValueError("The inputs changed after the study was measured.")
        return report

    lost = _refuse_lost_companies(root)
    sessions, column, group = _groups(root, PRICES_FROM)
    index = pd.DatetimeIndex(sessions)
    earned = np.full(group.shape, np.nan)
    for name, at in column.items():
        if name in frames:
            earned[:, at] = past_month(frames[name], index)
    chosen = [row for row in companies if row["note"] not in LEFT_OUT]
    found = signals(chosen, earned, group, column, index)
    last = quarter_ends(index)[-1]
    day = index[last].date()
    mapped = _on_the_map(chosen, last, group, column, day)
    _keep_map(root, mapped, numbers, day)
    shape = _shape(mapped) | {"day": str(day)}
    del earned

    funds = {row["ticker"] for row in companies if row["note"] in LEFT_OUT}
    sectors = {row["ticker"]: row["sector"] for row in chosen}
    data, similar = fair.compared(frames, index, funds, sectors)
    # Both questions are asked about the same months, those that are over for both.
    over = found[found["at"] + LONGER < len(index)].copy()
    place = pd.Index(data["names"]).get_indexer(over["ticker"])
    in_group = crowd.groups(data["dollars"])[over["at"], place] >= 0
    over = over[(place >= 0) & in_group].reset_index(drop=True)
    # No return of the known years may reach into the unseen ones. The months between
    # them belong to neither.
    opens = int(index.searchsorted(pd.Timestamp(UNSEEN_FROM)))
    over = over[(over["at"] + LONGER < opens) | (over["at"] >= opens)]
    over = over.reset_index(drop=True)
    days = index[over["at"].to_numpy()]
    unseen = days >= pd.Timestamp(UNSEEN_FROM)
    for part in (~unseen, unseen):
        months = over.loc[part, "at"].nunique()
        if part.sum() < FEWEST_A_MONTH * max(1, months):
            raise ValueError(f"Only {part.sum():,} signals in {months} months.")
    early = days < pd.Timestamp(HALFWAY)

    def judge(
        rows: np.ndarray,
        horizon: int,
        *,
        charged: bool,
        numbers: dict = similar,
        score: str = "score",
    ) -> dict:
        plan = bench.Plan("ranking", horizon=horizon, cell="M", charged=charged)
        table = over.loc[rows, ["ticker", "at"]].assign(score=over.loc[rows, score])
        return bench.judge(table.dropna(), numbers, index, plan, draws=DRAWS)

    def others(rows: np.ndarray) -> dict:
        return {
            "knows_in_5_sessions": judge(rows, SOONER, charged=False),
            "knows_in_63_sessions": judge(rows, LONGER, charged=False),
            "pays_in_21_sessions": judge(rows, HOLD, charged=True),
            "knows_plain": judge(rows, HOLD, charged=False, numbers=data),
            "pays_plain": judge(rows, LONGER, charged=True, numbers=data),
            "knows_from_other_industries": judge(
                rows, HOLD, charged=False, score="elsewhere"
            ),
        }

    known = judge(~unseen, HOLD, charged=False)
    opened = known["verdict"] == "pass"
    shown = over if opened else over[~unseen]
    report = {
        "prices_through": str(index[-1].date()),
        "inputs": inputs,
        "companies": int(shown["ticker"].nunique()),
        "without_prices": lost,
        "reports": sum(len(row["reports"]) for row in chosen),
        "without_description": sum(
            r["why"] == "no description" for row in chosen for r in row["reports"]
        ),
        "median_linked": float(shown["linked"].median()),
        "last_map": shape,
        "tries": bench.ATTEMPTS,
        "lucky_chance": round(bench.lucky_chance(bench.ATTEMPTS), 4),
        "known_years": known | _span(days[~unseen]),
        "known_others": others(~unseen),
        "opened": opened,
        "knows_something": False,
    }
    if not opened:
        # Nothing about the later years is computed, saved or shown.
        failed = known["verdict"] == "fail"
        report["verdict"] = "fail" if failed else "inconclusive"
    else:
        knows = judge(unseen, HOLD, charged=False)
        pays = judge(unseen, LONGER, charged=True)
        before = judge(unseen & early, LONGER, charged=True)
        since = judge(unseen & ~early, LONGER, charged=True)
        report |= {
            "verdict": verdict(knows, pays, before, since),
            "knows_something": knows["verdict"] == "pass",
            "knows": knows | _span(days[unseen]),
            "pays": pays,
            "before_halfway": before,
            "from_halfway": since,
            "others": others(unseen),
        }
    _write(root / "signals.csv.gz", _with_returns(shown, similar, index))
    # The result is written last. Its presence means that the study is measured.
    _write(result, (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return report


def _span(days: pd.DatetimeIndex) -> dict:
    return {
        "months": int(days.nunique()),
        "first_month": str(days.min().date()),
        "last_month": str(days.max().date()),
    }
