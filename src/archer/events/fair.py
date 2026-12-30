"""Do late companies still do worse in a fair comparison?

The plan was fixed in docs/studies/late-filings-fair.md before any new average was
computed.
"""

import gzip
import hashlib
import io
import json
from collections.abc import Callable, Collection, Iterable
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..companies.score import sector
from ..companies.table import is_fund
from . import bench, crowd, earnings, late
from .changes import _write
from .edgar import Edgar, index_rows
from .files import append_row, read_rows
from .prices import sudden

REPORTS = ("10-K", "10-Q")
# The year before the second part, to recognize a first notice.
FIRST_YEAR = 2003
PRICES_FROM = date(2002, 12, 2)
# The floor of the small trading group, in dollars traded on a usual day.
FLOOR = 2e6
# A finished quarter with fewer rows than these has a damaged index.
FEWEST_NOTICES, FEWEST_REPORTS = 30, 1000
# Tickers per download, between which a run can stop.
PART = 600
# Company pages that fail one after another mean that the SEC is down.
DOWN = 5
# Above this share of companies without a usable page, a person has to look.
MOST_UNUSABLE = 0.02
NOT_FOUND = "not found"
# A full collection with fewer companies than this is not the whole market.
FEWEST_COMPANIES = 4000
# With less than this, a result says more about the data than about late filers.
FEWEST_EVENTS = 300
MOST_WITHOUT_PRICES = 0.15
HOLD = 63
SOONER = (5, 21)
SMALL_EDGE_BP = 75.0
DRAWS = 5000
# Name, first and last filing date, first and last day of the prices to load. The
# prices start 13 months early, for the past year of each stock.
PARTS = (
    ("first", date(2015, 1, 1), date.max, date(2013, 12, 2), date.max),
    (
        "second",
        date(2004, 1, 1),
        date(2014, 12, 31),
        PRICES_FROM,
        date(2015, 4, 30),
    ),
)


def collect(
    edgar: Edgar,
    root: Path,
    *,
    today: date | None = None,
    only: Collection[str] | None = None,
    quarters: Collection[tuple[int, int]] | None = None,
) -> dict:
    """Save the listed companies with reports, and their late notices, once.

    `only` and `quarters` limit the work, for a short check.
    """
    root.mkdir(parents=True, exist_ok=True)
    asked = {
        "only": None if only is None else sorted(set(only)),
        "quarters": None if quarters is None else sorted(map(list, quarters)),
    }
    done = root / "coverage.json"
    if done.is_file():
        report = json.loads(done.read_text())
        if {key: report[key] for key in asked} != asked:
            raise ValueError("This folder holds a collection with other limits.")
        return report
    listed = edgar.companies()
    if only is not None:
        if unknown := set(only) - {c["ticker"] for c in listed}:
            raise ValueError(f"Not on the SEC's list: {sorted(unknown)}")
    today = today or datetime.now(UTC).date()
    now = (today.year, (today.month + 2) // 3)
    if quarters is None:
        quarters = [
            (year, quarter)
            for year in range(FIRST_YEAR, now[0] + 1)
            for quarter in range(1, 5)
            if (year, quarter) <= now
        ]
    reporting: set[int] = set()
    notices: list[dict] = []
    for year, quarter in sorted(quarters):
        rows = _quarter(edgar, year, quarter, (year, quarter) == now)
        reporting |= {r["cik"] for r in rows if r["form"] in REPORTS}
        notices += [r for r in rows if r["form"] in late.FORMS]
    wanted = [c for c in listed if only is None or c["ticker"] in only]
    companies, shared = _companies_of(wanted, reporting)
    whole = only is None and asked["quarters"] is None
    if whole and len(companies) < FEWEST_COMPANIES:
        # Nothing is saved, so the next try asks the SEC again.
        raise ValueError(f"Only {len(companies)} companies came from the SEC.")
    tickers = {c["cik"]: c["ticker"] for c in companies}
    filings = [
        r | {"ticker": tickers[r["cik"]]} for r in notices if r["cik"] in tickers
    ]
    _write_rows(root / "filings.jsonl", filings)
    _write_rows(root / "companies.jsonl", companies)
    report = {
        "companies": len(companies),
        "filings": len(filings),
        "shared_tickers": shared,
        "late_companies": _late_companies(notices, {c["cik_str"] for c in listed}),
    } | asked
    _write(done, (json.dumps(report, indent=2) + "\n").encode())
    return report


def _quarter(edgar: Edgar, year: int, quarter: int, newest: bool) -> list[dict]:
    """The notices and reports in one quarter's index."""
    try:
        rows = list(index_rows(edgar, year, quarter, late.FORMS + REPORTS))
    except requests.HTTPError as exc:
        # The index of a new quarter appears only after some days.
        if newest and getattr(exc.response, "status_code", None) in (403, 404):
            return []
        raise
    notices = sum(r["form"] in late.FORMS for r in rows)
    if not newest and (
        notices < FEWEST_NOTICES or len(rows) - notices < FEWEST_REPORTS
    ):
        raise ValueError(
            f"The index of {year} quarter {quarter} is damaged: {notices} notices "
            f"and {len(rows) - notices} reports."
        )
    return rows


def _companies_of(listed: list[dict], reporting: set[int]) -> tuple[list[dict], int]:
    """The listed companies that filed reports, and how many shared a ticker with an
    earlier one and were left out."""
    found: dict[str, dict] = {}
    shared = 0
    for company in listed:
        if company["cik_str"] not in reporting:
            continue
        ticker = company["ticker"]
        if ticker in found:
            shared += 1
            continue
        row = {"cik": company["cik_str"], "ticker": ticker, "name": company["title"]}
        found[ticker] = row
    return list(found.values()), shared


def _late_companies(notices: list[dict], listed: set[int]) -> dict:
    """Per year, how many companies were late, and how many of them are still listed."""
    years: dict[str, set[int]] = {}
    for row in notices:
        years.setdefault(row["filed"][:4], set()).add(row["cik"])
    return {
        year: {"all": len(found), "listed": len(found & listed)}
        for year, found in sorted(years.items())
    }


def _write_rows(path: Path, rows: Iterable[dict]) -> None:
    _write(path, "".join(json.dumps(row) + "\n" for row in rows).encode())


def _coverage(root: Path) -> dict:
    path = root / "coverage.json"
    if not path.is_file():
        raise ValueError("Run fair-collect to its end first.")
    return json.loads(path.read_text())


def save_prices(
    root: Path,
    *,
    floor: float = FLOOR,
    start: date = PRICES_FROM,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    until: Callable[[], bool] = lambda: False,
) -> dict:
    """Freeze prices in parts, so that a run can stop between two of them. `left`
    counts the tickers that this call did not reach. Stocks that never traded `floor`
    dollars on a usual day are left out."""
    _coverage(root)
    # Nothing may be measured on a part of the prices.
    (root / "priced.json").unlink(missing_ok=True)
    tickers = {c["ticker"] for c in read_rows(root / "companies.jsonl")}
    # Every call of earnings.save_prices also asks for these.
    asked = {r["ticker"] for r in read_rows(root / "filings.jsonl")}
    asked.add(earnings.MARKET)
    wanted = tickers | asked
    todo = sorted(wanted - _had(root))
    parts = [todo[i : i + PART] for i in range(0, len(todo), PART)] or [[]]
    for number, part in enumerate(parts):
        if number and until():
            break
        earnings.save_prices(root, clock=clock, extra=part, floor=floor, start=start)
        asked |= set(part)
    have = _had(root)
    report = {
        "saved": len(wanted & have),
        "missing": sorted(asked - have),
        "left": len(wanted - have - asked),
    }
    if not report["left"]:
        _write(root / "priced.json", json.dumps(report).encode())
    return report


def _had(root: Path) -> set[str]:
    """Tickers with a price file, or known to trade too little for one."""
    thin = root / "thin.txt"
    listed = set(thin.read_text().split()) if thin.is_file() else set()
    return listed | {path.stem for path in (root / "prices").glob("*.csv")}


def price_files(root: Path) -> list[Path]:
    if not (root / "priced.json").is_file():
        raise ValueError("Run fair-prices to its end first.")
    return sorted((root / "prices").glob("*.csv"))


def priced_companies(root: Path) -> list[dict]:
    """The companies with prices. The market is not one of them, though it is listed."""
    priced = {path.stem for path in price_files(root)} - {earnings.MARKET}
    return [c for c in read_rows(root / "companies.jsonl") if c["ticker"] in priced]


def _industry(edgar: Edgar, company: dict) -> dict:
    """One company's industry code. A page that cannot be used raises."""
    return described(company, edgar.about(company["cik"])["sic"], None)


def describe(
    edgar: Edgar,
    root: Path,
    *,
    until: Callable[[], bool] = lambda: False,
    read: Callable[[Edgar, dict], dict] = _industry,
) -> dict:
    """Save the industry of every company with prices. Safe to stop and repeat.

    `read` makes the line of a company from its page at the SEC.
    """
    companies = priced_companies(root)
    path = root / "industries.jsonl"
    done = {row["cik"]: row for row in read_rows(path)}
    # Unknown industries are saved only at the end of a full pass, if they are few.
    held: list[dict] = []
    in_a_row = 0
    for company in companies:
        cik = company["cik"]
        if cik in done:
            # An answer from an earlier run stands between two failures of this one.
            in_a_row = 0
            continue
        if until():
            break
        try:
            row = read(edgar, company)
        except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
            note = _problem(exc)
            held.append(_unknown(company, note))
            # A page that is not there is an answer, not a sign that the SEC is down.
            in_a_row = 0 if note == NOT_FOUND else in_a_row + 1
            if in_a_row >= DOWN:
                raise RuntimeError("The SEC does not answer as expected.") from exc
            continue
        in_a_row = 0
        append_row(path, row)
        done[cik] = row
    else:
        saved = [done[c["cik"]] for c in companies if c["cik"] in done]
        refuse_unusable([*saved, *held], len(companies), RuntimeError)
        for row in held:
            append_row(path, row)
            done[row["cik"]] = row
    found = [done[c["cik"]] for c in companies if c["cik"] in done]
    return {
        "companies": len(companies),
        "left": len(companies) - len(found),
        "unknown": sum(row["sic"] is None for row in found),
    }


def _problem(exc: Exception) -> str:
    """Why a company page gave no industry."""
    if getattr(getattr(exc, "response", None), "status_code", None) == 404:
        return NOT_FOUND
    # A notice instead of JSON is a failed request, not a page of another shape.
    if isinstance(exc, requests.RequestException):
        return f"does not load: {type(exc).__name__}"
    return "unexpected page"


def refuse_unusable(rows: list[dict], companies: int, error: type[Exception]) -> None:
    """Stop for a person when too many of the companies have no usable page."""
    unusable = sum(row["note"] is not None for row in rows)
    if unusable > MOST_UNUSABLE * companies:
        raise error(f"{unusable} of {companies} companies have no usable page.")


def _unknown(company: dict, note: str) -> dict:
    return described(company, None, note)


def described(company: dict, sic: str | None, note: str | None) -> dict:
    return {
        "cik": company["cik"],
        "ticker": company["ticker"],
        "sic": sic,
        "fund": is_fund(company["name"], sic),
        "note": note,
    }


def first_notices(rows: list[dict]) -> list[dict]:
    """Each notice without one by the same company in the 365 days before it, by the
    rule of `late.events`. An ignored notice still counts for the next one."""
    last: dict[str, date] = {}
    found = []
    for row in sorted(rows, key=lambda r: (r["filed"], r["accession"])):
        filed = date.fromisoformat(row["filed"])
        before = last.get(row["ticker"])
        last[row["ticker"]] = filed
        if not before or filed - before > late.QUIET:
            found.append(row)
    return found


def _events(
    notices: list[dict],
    first: date,
    last: date,
    index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """The first notices filed within one part, up to the last frozen price. `at` is
    the last session on or before the filing date."""
    through = index[-1].date()
    chosen = [
        row
        for row in notices
        if first <= date.fromisoformat(row["filed"]) <= min(last, through)
    ]
    filed = pd.DatetimeIndex([row["filed"] for row in chosen])
    table = pd.DataFrame(
        chosen, columns=["ticker", "cik", "accession", "form", "filed"]
    )
    table["at"] = index.searchsorted(filed, side="right").astype(np.int64) - 1
    if (table["at"] < 0).any():
        raise ValueError("A notice is older than the prices.")
    return table


def load(
    paths: list[Path],
    start: date,
    end: date,
    digest=None,
    changes: list[dict] | None = None,
) -> dict[str, pd.DataFrame]:
    """The prices of one window, without stocks that have no usable day in it.

    `changes` collects every sudden price change in the whole files.
    """
    columns = [*earnings.PRICES, "Volume"]
    frames = {}
    for path in paths:
        content = path.read_bytes()
        if digest is not None:
            digest.update(path.name.encode() + content)
        read = pd.read_csv(io.BytesIO(content), index_col=0, parse_dates=True)
        if changes is not None:
            changes += sudden(path.stem, read)
        read = read.loc[str(start) : None if end == date.max else str(end)]
        # Thousands of files as read would take gigabytes. One block each is small.
        values = read[columns].to_numpy(dtype=float)
        frame = pd.DataFrame(values, index=read.index, columns=columns)
        if path.stem == earnings.MARKET or earnings.usable(frame).any():
            frames[path.stem] = frame
    return frames


def compared(
    frames: dict[str, pd.DataFrame],
    index: pd.DatetimeIndex,
    funds: set[str],
    sectors: dict[str, str],
    horizons: Collection[int] = earnings.HORIZONS,
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """The tables of one market, plain and against similar stocks. Empties `frames`."""
    data = crowd.panels(frames, index)
    del data["move"], data["volume"]
    for horizon in set(earnings.HORIZONS) - set(horizons):
        del data[f"return_{horizon}"]
    # A fund is neither an event nor a similar stock.
    data["dollars"][:, np.isin(data["names"], list(funds))] = np.nan
    similar = bench.neutral(data, frames, index, sectors)
    frames.clear()
    return data, similar


def _judge_part(
    events: pd.DataFrame,
    frames: dict[str, pd.DataFrame],
    index: pd.DatetimeIndex,
    funds: set[str],
    sectors: dict[str, str],
    by_years: bool,
) -> tuple[dict, dict, pd.DataFrame]:
    """The main result of one part, its secondary ones, and what a person needs for
    each event: its group and its three returns.

    Empties `frames`, to free memory before the draws.
    """
    data, similar = compared(frames, index, funds, sectors)

    def plan(horizon: int = HOLD) -> bench.Plan:
        return bench.Plan("avoid", horizon=horizon, small_bp=SMALL_EDGE_BP)

    def judge(chosen: pd.DataFrame, numbers: dict = similar, horizon=HOLD) -> dict:
        signals = chosen[["ticker", "at"]]
        return bench.judge(signals, numbers, index, plan(horizon), draws=DRAWS)

    main = judge(events)
    secondary = {f"{h}_sessions": judge(events, horizon=h) for h in SOONER} | {
        "annual": judge(events[events["form"] == "NT 10-K"]),
        "quarterly": judge(events[events["form"] == "NT 10-Q"]),
        "plain": judge(events, data),
    }
    # Only the first part has notices on both sides of the split.
    if by_years:
        early = events["filed"] < str(earnings.SPLIT)
        secondary["before_2021"] = judge(events[early])
        secondary["from_2021"] = judge(events[~early])
    column = pd.Index(data["names"]).get_indexer(events["ticker"])
    tier = crowd.groups(data["dollars"])
    groups, market = [], []
    for at, c in zip(events["at"], column, strict=True):
        known = c >= 0 and tier[at, c] >= 0
        groups.append(earnings.TIERS[tier[at, c]][0] if known else "")
        market.append(data[f"return_{HOLD}"][at, c] if c >= 0 else np.nan)
    details = pd.DataFrame(
        {"group": groups, "beyond_market": market}, index=events.index
    )
    keys = pd.MultiIndex.from_frame(events[["ticker", "at"]])
    for name, numbers in (("beyond_group", data), ("beyond_similar", similar)):
        found = bench.values(events[["ticker", "at"]], numbers, index, plan())
        details[name] = found.set_index(["ticker", "at"])["value"].reindex(keys).array
    return main, secondary, details


def _verdict(first: dict, second: dict) -> str:
    """The plan's rule for the two parts together."""
    if first["verdict"] != "pass":
        return "fail"
    return "pass" if second["verdict"] == "pass" else "inconclusive"


def missing(root: Path) -> dict:
    """Companies for which no price came, late ones apart: [lost, of how many]."""
    price_files(root)
    had = _had(root)
    filers = {row["ticker"] for row in read_rows(root / "filings.jsonl")}
    counts = {"late": [0, 0], "others": [0, 0]}
    for company in read_rows(root / "companies.jsonl"):
        ticker = company["ticker"]
        if ticker == earnings.MARKET:
            continue
        side = counts["late" if ticker in filers else "others"]
        side[0] += ticker not in had
        side[1] += 1
    return counts


def measure(root: Path) -> dict:
    """Judge both parts once. A second call returns the saved result."""
    coverage = _coverage(root)
    paths = price_files(root)
    companies = [
        c for c in read_rows(root / "companies.jsonl") if c["ticker"] != earnings.MARKET
    ]
    priced = priced_companies(root)
    described = {row["cik"]: row for row in read_rows(root / "industries.jsonl")}
    if left := sum(c["cik"] not in described for c in priced):
        raise ValueError(f"Run fair-companies to its end first: {left} are left.")
    rows = [described[c["cik"]] for c in priced]
    refuse_unusable(rows, len(priced), ValueError)

    digest = hashlib.sha256()
    for name in (
        "companies.jsonl",
        "filings.jsonl",
        "coverage.json",
        "through.txt",
        "industries.jsonl",
    ):
        digest.update(name.encode() + (root / name).read_bytes())
    result = root / "result.json"
    if result.is_file():
        for path in paths:
            digest.update(path.name.encode() + path.read_bytes())
        report = json.loads(result.read_text())
        if report["inputs"] != digest.hexdigest():
            raise ValueError("The inputs changed after the study was measured.")
        return report

    without_prices = missing(root)
    for side, (lost, of) in without_prices.items():
        if lost > MOST_WITHOUT_PRICES * of:
            raise ValueError(f"{lost} of {of} {side} companies have no prices.")
    funds = {row["ticker"] for row in rows if row["fund"]}
    sectors = {row["ticker"]: sector(row["sic"]) for row in rows if row["sic"]}
    notices = read_rows(root / "filings.jsonl")
    firsts = first_notices(notices)
    sessions = earnings.frozen_sessions(root, PRICES_FROM)
    judged, secondary, tables = {}, {}, []
    changes: list[dict] = []
    for number, (name, first, last, start, end) in enumerate(PARTS):
        index = pd.DatetimeIndex([day for day in sessions if start <= day <= end])
        frames = load(
            paths,
            start,
            end,
            digest if number == 0 else None,
            changes if number == 0 else None,
        )
        events = _events(firsts, first, last, index)
        main, others, details = _judge_part(
            events, frames, index, funds, sectors, by_years=name == "first"
        )
        if name == "first" and main["events"] < FEWEST_EVENTS:
            raise ValueError(
                f"Only {main['events']} usable events in the first part. "
                f"Left out: {main['dropped']}."
            )
        judged[name], secondary[name] = main, others
        session = [str(index[at].date()) for at in events["at"]]
        tables.append(events.assign(part=name, session=session).join(details))

    columns = [
        "part",
        "ticker",
        "cik",
        "accession",
        "form",
        "filed",
        "session",
        "group",
        "beyond_market",
        "beyond_group",
        "beyond_similar",
    ]
    lines = pd.concat([table[columns] for table in tables], ignore_index=True)
    report = {
        "verdict": _verdict(judged["first"], judged["second"]),
        **judged,
        "secondary": secondary,
        "prices_through": str(sessions[-1]),
        "inputs": digest.hexdigest(),
        "companies": len(companies),
        "stocks": len(priced),
        "funds": len(funds),
        "without_industry": sum(c["ticker"] not in sectors for c in priced),
        "notices": len(notices),
        "first_notices": {
            name: len(table) for (name, *_), table in zip(PARTS, tables, strict=True)
        },
        "late_companies": coverage["late_companies"],
        "missing_prices": without_prices,
        "tries": bench.ATTEMPTS,
        "lucky_chance": round(bench.lucky_chance(bench.ATTEMPTS), 4),
    }
    content = lines.to_csv(index=False, float_format="%.6f").encode()
    _write(root / "events.csv.gz", gzip.compress(content, mtime=0))
    # The prices are too large to keep. This finds an odd one later.
    content = (json.dumps(changes) + "\n").encode()
    _write(root / "sudden.json.gz", gzip.compress(content, mtime=0))
    # The result is written last. Its presence means that the study is measured.
    _write(result, (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return report
