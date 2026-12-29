"""Do US stocks follow slowly when the countries they sell to rise or fall?

The plan was fixed in docs/studies/foreign-sales.md before any price was collected.
"""

import gzip
import hashlib
import io
import json
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Collection
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..companies.score import sector
from ..sessions import market_hours
from . import bench, crowd, earnings, fair
from .changes import _write
from .edgar import Edgar, available, on_exchange
from .files import read_rows
from .prices import broken

# Revenue by country and region from annual reports, by Ahmed Ayman Ahmed, CC BY 4.0.
# https://github.com/nap0-leon/XBRL-Geography-Data
TABLE = (
    "https://raw.githubusercontent.com/nap0-leon/XBRL-Geography-Data/"
    "2a954716940e2b834203018771298bab416061df/data/geo_revenue.csv"
)
FINGERPRINT = "ec54b8e82c37441630afc749603d51d5ce9ed614688f434f29ac8272731119b3"
FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A"})
# One fund in New York for each country that has one.
COUNTRIES = {
    "ARE": "UAE", "ARG": "ARGT", "AUS": "EWA", "AUT": "EWO", "BEL": "EWK",
    "BRA": "EWZ", "CAN": "EWC", "CHE": "EWL", "CHL": "ECH", "CHN": "MCHI",
    "DEU": "EWG", "DNK": "EDEN", "ESP": "EWP", "FIN": "EFNL", "FRA": "EWQ",
    "GBR": "EWU", "GRC": "GREK", "HKG": "EWH", "IDN": "EIDO", "IND": "INDA",
    "IRL": "EIRL", "ISR": "EIS", "ITA": "EWI", "JPN": "EWJ", "KOR": "EWY",
    "MEX": "EWW", "MYS": "EWM", "NLD": "EWN", "NOR": "NORW", "NZL": "ENZL",
    "PER": "EPU", "PHL": "EPHE", "POL": "EPOL", "QAT": "QAT", "SAU": "KSA",
    "SGP": "EWS", "SWE": "EWD", "THA": "THD", "TUR": "TUR", "TWN": "EWT",
    "VNM": "VNM", "ZAF": "EZA",
}  # fmt: skip
EUROPE, ASIA, LATIN, EMERGING, ABROAD = "VGK", "AAXJ", "ILF", "VWO", "VEU"
PACIFIC = {"VPL": 0.5, ASIA: 0.5}
AMERICAS = {"EWC": 0.5, LATIN: 0.5}
FUNDS = frozenset(COUNTRIES.values()) | {EUROPE, "VPL", ASIA, LATIN, EMERGING, ABROAD}
# The ten places with the most foreign sales. The study needs all of them.
LARGEST = (ABROAD, EUROPE, ASIA, "MCHI", "EWC", "EWU", "VPL", LATIN, "EWG", "EWJ")
HOME, UNKNOWN = "home", "unknown"

PRICES_FROM = date(2011, 1, 3)
FIRST = date(2012, 1, 1)
# The studies that gave the idea end here.
UNSEEN_FROM = date(2015, 4, 1)
MONTH, YEAR = 21, 252
HOLD, LONGER, SOONER = 21, 63, 5
# A report counts until this long after it came out, if no newer one replaced it.
OLDEST = timedelta(days=460)
LEAST_ABROAD, MOST_UNKNOWN = 0.10, 0.10
# A big move is this many times the usual one, in a place with this share of sales.
BIG, NOTABLE = 2.0, 0.05
FEWEST_COMPANIES, FEWEST_MONTHS, FEWEST_A_MONTH = 1000, 100, 300
MOST_WITHOUT_PRICES = 0.15
DRAWS = 5000


# Where a row of the table lies.


def place(words: str, beside_home: bool) -> dict[str, float] | str:
    """The funds that stand for a region, by the names that companies use.

    `beside_home` says that the same report has a row for the US, so "Americas" means
    the rest of them. The rules were written from the names, without any price.
    """
    text = f" {re.sub(r'[^a-z]+', ' ', words.lower()).strip()} "

    def has(*names: str) -> bool:
        return any(name in text for name in names)

    found: list[dict[str, float]] = []
    if has("europe", "emea", " eu ", "nordic", "scandinavia"):
        found.append({EUROPE: 1.0})
    elif has("middle east", "africa", "emerging market"):
        found.append({EMERGING: 1.0})
    if has("pacific", "apac", " apj ", "oceania", "far east", "australasia"):
        found.append(PACIFIC)
    elif has("asia", " greater china "):
        found.append({ASIA: 1.0})
    if has("latin", "south america", "central america", "caribbean"):
        found.append({LATIN: 1.0})
    if found:
        mixed: Counter = Counter()
        for funds in found:
            for fund, part in funds.items():
                mixed[fund] += part / len(found)
        return dict(mixed)

    outside = has(
        " non us", " nonus", " non united", " outside", "other than u", "excluding u",
        " non north", "foreign", "international", "rest of world", "rest of the world",
        "restof world", "rest of countries",
    )  # fmt: skip
    north = has("north america", "northamerica")
    if north or has("americas", " america "):
        if has("excluding u", "other than u") or (beside_home and not outside):
            return {"EWC": 1.0} if north else AMERICAS
        return {ABROAD: 1.0} if outside else HOME
    if outside:
        return {ABROAD: 1.0}
    if has("united states", " us ", " usa ", "domestic"):
        return HOME
    others = (
        r" (all )?others? ?(countr(y|ies|ys)|nations?|geographic(al)?|areas?|regions?"
        r"|locations?|segments?|markets?|places?| )* "
    )
    if beside_home and re.fullmatch(others, text):
        return {ABROAD: 1.0}
    return UNKNOWN


def shares(table: pd.DataFrame) -> dict[str, dict]:
    """For every report, the share of its sales in each fund's place and at home.

    What cannot be placed, and what the rows leave out, counts as unknown.
    """
    rows = table[table["nested"].isna() & (table["revenue_musd"] > 0)]
    words = rows["member_words"].fillna("")
    rows = rows[~words.str.contains("eliminat", case=False)]
    result = {}
    for accession, report in rows.groupby("adsh", sort=True):
        sales = report["revenue_musd"].to_numpy()
        # A few reports give no total of their own, or a smaller one than their rows.
        total = np.nanmax([report["filing_revenue_musd"].iloc[0], sales.sum()])
        beside_home = bool(report["kind"].isin(["domestic", "state"]).any())
        parts: Counter = Counter({UNKNOWN: max(0.0, 1 - sales.sum() / total)})
        for row, sold in zip(report.itertuples(), sales, strict=True):
            where = _where(row, beside_home)
            if isinstance(where, str):
                where = {where: 1.0}
            for name, part in where.items():
                parts[name] += part * sold / total
        result[str(accession)] = {
            "cik": int(report["cik"].iloc[0]),
            HOME: parts.pop(HOME, 0.0),
            UNKNOWN: parts.pop(UNKNOWN),
            "places": {name: float(x) for name, x in sorted(parts.items())},
        }
    return result


def _where(row, beside_home: bool) -> dict[str, float] | str:
    if row.kind in ("domestic", "state"):
        return HOME
    if row.kind == "foreign_total":
        return {ABROAD: 1.0}
    if row.kind == "country":
        if row.iso3 in ("USA", "PRI"):
            return HOME
        fund = COUNTRIES.get(row.iso3)
        return UNKNOWN if fund is None else {fund: 1.0}
    if row.kind == "region":
        return place(str(row.member_words), beside_home)
    raise ValueError(f"Unknown kind of row in the table of sales: {row.kind!r}.")


# Collecting.


def _fetch() -> bytes:
    response = requests.get(TABLE, timeout=60)
    response.raise_for_status()
    return response.content


def collect(
    edgar: Edgar,
    root: Path,
    *,
    only: Collection[str] | None = None,
    fetch: Callable[[], bytes] = _fetch,
) -> dict:
    """Save the table of sales and its companies that are listed today, once.

    `only` limits the work to some tickers, for a short check.
    """
    root.mkdir(parents=True, exist_ok=True)
    asked = None if only is None else sorted(set(only))
    done = root / "coverage.json"
    if done.is_file():
        report = json.loads(done.read_text())
        if report["only"] != asked:
            raise ValueError("This folder holds a collection with other limits.")
        return report
    content = fetch()
    if hashlib.sha256(content).hexdigest() != FINGERPRINT:
        raise ValueError("The table of sales is not the registered one.")
    _write(root / "sales.csv.gz", gzip.compress(content, mtime=0))
    known = {row["cik"] for row in shares(_sales(root)).values()}
    listed = [c for c in edgar.listings() if on_exchange(c)]
    if only is not None:
        if missing := set(only) - {c["ticker"] for c in listed if c["cik"] in known}:
            raise ValueError(f"Not in the table, or not listed: {sorted(missing)}")
        listed = [c for c in listed if c["ticker"] in only]
    # Two companies under one ticker would share its prices. The first one counts.
    rows: dict[str, dict] = {}
    for company in listed:
        if company["cik"] in known:
            row = {key: company[key] for key in ("cik", "ticker", "name")}
            rows.setdefault(company["ticker"], row)
    if only is None and len(rows) < FEWEST_COMPANIES:
        raise ValueError(f"Only {len(rows)} companies of the table are listed.")
    text = "".join(json.dumps(row) + "\n" for row in rows.values())
    _write(root / "companies.jsonl", text.encode())
    report = {"in_the_table": len(known), "companies": len(rows), "only": asked}
    _write(done, (json.dumps(report, indent=2) + "\n").encode())
    return report


def _sales(root: Path) -> pd.DataFrame:
    path = root / "sales.csv.gz"
    if not path.is_file():
        raise ValueError("Run foreign-collect first.")
    return pd.read_csv(path, low_memory=False)


def save_prices(
    root: Path,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    until: Callable[[], bool] = lambda: False,
) -> dict:
    """Freeze the prices of the funds and of every company that ever traded enough."""
    # A fund counts however little it trades, because nobody buys it here.
    funds = earnings.save_prices(root, clock=clock, extra=FUNDS, start=PRICES_FROM)
    saved = fair.save_prices(root, clock=clock, until=until, start=PRICES_FROM)
    return saved | {"funds_missing": sorted(FUNDS & set(funds["missing"]))}


def describe(
    edgar: Edgar, root: Path, *, until: Callable[[], bool] = lambda: False
) -> dict:
    """Save each company's industry and the minute its reports became public."""
    wanted: dict[int, set[str]] = {}
    for accession, row in shares(_sales(root)).items():
        wanted.setdefault(row["cik"], set()).add(accession)
    return fair.describe(edgar, root, until=until, read=partial(_dated, wanted))


def _dated(wanted: dict[int, set[str]], edgar: Edgar, company: dict) -> dict:
    page = edgar.about(company["cik"])
    left = set(wanted[company["cik"]])
    times = {}
    for report in edgar.reports(company["cik"], FORMS, page):
        if report["accession"] in left:
            times[report["accession"]] = report["accepted"]
            left.remove(report["accession"])
        # Older lists of filings are asked for only while a report is missing.
        if not left:
            break
    return fair.described(company, page["sic"], None) | {"accepted": times}


# The signal.


def month_ends(index: pd.DatetimeIndex) -> np.ndarray:
    """The row of the last session of every month that is over."""
    months = index.to_period("M").asi8
    return np.flatnonzero(months[1:] != months[:-1])


def moves(
    frames: dict[str, pd.DataFrame], index: pd.DatetimeIndex
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """What each fund earned beyond SPY in the 21 sessions up to each close, and
    whether that was a big move for it. Unknown moves are not numbers."""

    def gains(name: str) -> pd.Series:
        frame = frames[name].reindex(index)
        bad = broken(frame)
        price = frame["Adj Close"].where(earnings.usable(frame) & ~bad)
        breaks = pd.Series(bad, index=index).cumsum()
        whole = breaks.eq(breaks.shift(MONTH))
        return (price / price.shift(MONTH) - 1).where(whole)

    market = gains(earnings.MARKET)
    funds = sorted(FUNDS & frames.keys())
    moved = pd.DataFrame({name: gains(name) - market for name in funds}, index=index)
    # The sessions before this move, so that it does not define what is usual.
    usual = moved.rolling(YEAR, min_periods=YEAR // 2).std().shift(MONTH)
    return moved, moved.abs() > BIG * usual


def signals(
    reports: dict[str, dict],
    companies: list[dict],
    frames: dict[str, pd.DataFrame],
    index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """One row per company and month end, from what was public at that close."""
    moved, big = moves(frames, index)
    funds = {name: i for i, name in enumerate(moved.columns)}
    ends = [at for at in month_ends(index) if index[at].date() >= FIRST]
    closes = [market_hours(index[at].date())[1] for at in ends]
    earned, large = moved.to_numpy(), big.to_numpy()
    rows = []
    for company in companies:
        dated = sorted(
            (available(when), accession)
            for accession, when in company.get("accepted", {}).items()
            if accession in reports
        )
        times = [when for when, _ in dated]
        for at, close in zip(ends, closes, strict=True):
            newest = bisect_right(times, close) - 1
            if newest < 0 or close - times[newest] > OLDEST:
                continue
            report = reports[dated[newest][1]]
            score = abroad = 0.0
            unknown, notable = report[UNKNOWN], False
            for name, share in report["places"].items():
                move = earned[at, funds[name]] if name in funds else np.nan
                if np.isnan(move):
                    unknown += share
                    continue
                score += share * move
                abroad += share
                notable |= share >= NOTABLE and bool(large[at, funds[name]])
            if abroad < LEAST_ABROAD or unknown > MOST_UNKNOWN:
                continue
            row = (company["ticker"], at, score, score / abroad, abroad, notable)
            rows.append(row)
    names = ["ticker", "at", "score", "by_foreign_sales", "abroad", "big"]
    return pd.DataFrame(rows, columns=names).astype({"at": np.int64, "big": bool})


# Judging.


def verdict(knows: dict, pays: dict, before: dict, since: dict) -> str:
    """The rule of the plan. Only what is left after costs can pass."""
    if knows["verdict"] == "fail":
        return "fail"
    halves = all((half["main_bp"] or 0) > 0 for half in (before, since))
    both = knows["verdict"] == pays["verdict"] == "pass"
    return "pass" if both and halves else "inconclusive"


def _refuse_gaps(root: Path, frames: dict[str, pd.DataFrame]) -> int:
    """How many companies have no prices. Too many of them stop the study."""
    companies = read_rows(root / "companies.jsonl")
    lost = len(json.loads((root / "priced.json").read_text())["missing"])
    if lost > MOST_WITHOUT_PRICES * len(companies):
        raise ValueError(f"{lost:,} of {len(companies):,} companies have no prices.")
    if gone := sorted(set(LARGEST) - frames.keys()):
        raise ValueError(f"No prices for the places {gone}.")
    return lost


def measure(root: Path) -> dict:
    """Judge the study once. A second call returns the saved result."""
    paths = fair.price_files(root)
    companies = [
        row
        for row in read_rows(root / "industries.jsonl")
        if row["ticker"] in {path.stem for path in paths}
    ]
    if len(companies) != len(fair.priced_companies(root)):
        raise ValueError("Run foreign-companies to its end first.")
    fair.refuse_unusable(companies, len(companies), ValueError)
    digest = hashlib.sha256()
    for name in ("sales.csv.gz", "companies.jsonl", "industries.jsonl"):
        digest.update((root / name).read_bytes())
    frames = fair.load(paths, PRICES_FROM, date.max, digest)
    inputs = digest.hexdigest()
    result = root / "result.json"
    if result.is_file():
        report = json.loads(result.read_text())
        if report["inputs"] != inputs:
            raise ValueError("The inputs changed after the study was measured.")
        return report

    lost = _refuse_gaps(root, frames)
    index = pd.DatetimeIndex(earnings.frozen_sessions(root, PRICES_FROM))
    reports = shares(_sales(root))
    chosen = [row for row in companies if not row["fund"]]
    found = signals(reports, chosen, frames, index)
    places = sorted(FUNDS & frames.keys())
    # The places are neither events nor similar stocks.
    for name in places:
        del frames[name]
    sectors = {row["ticker"]: sector(row["sic"]) for row in chosen}
    funds = {row["ticker"] for row in companies if row["fund"]}
    data, similar = fair.compared(frames, index, funds, sectors)

    # Both questions are asked about the same months, those that are over for both.
    over = found[found["at"] + LONGER < len(index)].copy()
    column = pd.Index(data["names"]).get_indexer(over["ticker"])
    group = crowd.groups(data["dollars"])[over["at"], column]
    over = over[(column >= 0) & (group >= 0)].reset_index(drop=True)
    day = index[over["at"].to_numpy()]
    unseen = day >= pd.Timestamp(UNSEEN_FROM)
    months = int(over.loc[unseen, "at"].nunique())
    if months < FEWEST_MONTHS or unseen.sum() < FEWEST_A_MONTH * months:
        raise ValueError(f"Only {unseen.sum():,} signals in {months} months.")
    early = day < pd.Timestamp(earnings.SPLIT)

    def judge(
        rows: np.ndarray,
        horizon: int,
        *,
        charged: bool,
        numbers: dict = similar,
        score: str = "score",
    ) -> dict:
        plan = bench.Plan("ranking", horizon=horizon, cell="M", charged=charged)
        wanted = over.loc[rows, ["ticker", "at"]].assign(score=over.loc[rows, score])
        return bench.judge(wanted, numbers, index, plan, draws=DRAWS)

    knows = judge(unseen, HOLD, charged=False)
    pays = judge(unseen, LONGER, charged=True)
    before = judge(unseen & early, LONGER, charged=True)
    since = judge(unseen & ~early, LONGER, charged=True)
    big = over["big"].to_numpy()
    report = {
        "from": str(UNSEEN_FROM),
        "first_month": str(day[unseen].min().date()),
        "last_month": str(day[unseen].max().date()),
        "prices_through": str(index[-1].date()),
        "inputs": inputs,
        "months": months,
        "companies": int(over.loc[unseen, "ticker"].nunique()),
        "without_prices": lost,
        "reports": len(reports),
        "undated_reports": _undated(reports, chosen),
        "places_without_prices": sorted(FUNDS - set(places)),
        "median_abroad": round(float(over.loc[unseen, "abroad"].median()), 4),
        "tries": bench.ATTEMPTS,
        "lucky_chance": round(bench.lucky_chance(bench.ATTEMPTS), 4),
        "verdict": verdict(knows, pays, before, since),
        "knows_something": knows["verdict"] == "pass",
        "knows": knows,
        "pays": pays,
        "before_2021": before,
        "from_2021": since,
        "secondary": {
            "knows_in_5_sessions": judge(unseen, SOONER, charged=False),
            "knows_in_63_sessions": judge(unseen, LONGER, charged=False),
            "pays_in_21_sessions": judge(unseen, HOLD, charged=True),
            "knows_plain": judge(unseen, HOLD, charged=False, numbers=data),
            "pays_plain": judge(unseen, LONGER, charged=True, numbers=data),
            "knows_in_seen_years": judge(~unseen, HOLD, charged=False),
            "knows_by_foreign_sales": judge(
                unseen, HOLD, charged=False, score="by_foreign_sales"
            ),
            "knows_after_big_moves": judge(unseen & big, HOLD, charged=False),
        },
    }
    _write(root / "signals.csv.gz", _with_returns(over, similar, index))
    # The result is written last. Its presence means that the study is measured.
    _write(result, (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return report


def _undated(reports: dict[str, dict], companies: list[dict]) -> int:
    """Reports of these companies whose minute the SEC's lists do not show."""
    ciks = {row["cik"] for row in companies}
    dated = {accession for row in companies for accession in row.get("accepted", {})}
    ours = {accession for accession, row in reports.items() if row["cik"] in ciks}
    return len(ours - dated)


def _with_returns(over: pd.DataFrame, similar: dict, index: pd.DatetimeIndex) -> bytes:
    """Every signal with what the stock then earned beyond similar ones, so that a
    test of several signals together needs no prices."""
    rows = over.copy()
    rows["month_end"] = index[rows["at"].to_numpy()].date
    column = pd.Index(similar["names"]).get_indexer(rows["ticker"])
    for horizon in (SOONER, HOLD, LONGER):
        rows[f"return_{horizon}"] = similar[f"return_{horizon}"][rows["at"], column]
    rows["group"] = crowd.groups(similar["dollars"])[rows["at"], column]
    text = io.StringIO()
    rows.drop(columns="at").to_csv(text, index=False, float_format="%.6g")
    return gzip.compress(text.getvalue().encode(), mtime=0)
