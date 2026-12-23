"""Do stocks keep falling after a company says its report will be late?

The plan was fixed in docs/studies/late-filings.md before any result existed.
"""

import gzip
import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import crowd, earnings
from .crowd import edges, groups, panels
from .earnings import SPLIT, TIERS, frozen_sessions
from .edgar import Edgar, Filing
from .files import append_row, read_rows
from .study import summarize

FORMS = ("NT 10-K", "NT 10-Q")
# One year before the prices start, to recognize a first notice.
FIRST_YEAR = 2014
PRIMARY = 63
QUIET = timedelta(days=365)
SMALL_EDGE_BP = 75.0
ARCHIVES = "https://www.sec.gov/Archives/edgar"


def notices(edgar: Edgar, year: int, quarter: int) -> Iterator[dict]:
    """Every late notice of a quarter, also from companies that no longer exist."""
    page = edgar._get(f"{ARCHIVES}/full-index/{year}/QTR{quarter}/master.gz").content
    if page[:2] == b"\x1f\x8b":
        page = gzip.decompress(page)
    for line in page.decode("latin-1").splitlines():
        parts = line.split("|")
        if len(parts) == 5 and parts[2] in FORMS:
            cik, _, form, filed, name = parts
            accession = name.rsplit("/", 1)[-1].removesuffix(".txt")
            yield {
                "cik": int(cik),
                "form": form,
                "filed": filed,
                "accession": accession,
            }


def collect(
    edgar: Edgar, root: Path, *, compare: Path, today: date | None = None
) -> dict:
    """Save the notices of listed companies, and count those of all companies.

    `compare` is the company list of an earlier study. It supplies the ordinary stocks,
    whether or not they ever filed late.
    """
    root.mkdir(parents=True, exist_ok=True)
    path, done = root / "filings.jsonl", root / "coverage.json"
    if done.is_file():
        return json.loads(done.read_text())
    ordinary = [row for row in read_rows(compare) if row["used"]]
    if not ordinary:
        raise ValueError(f"No companies to compare with in {compare}.")
    today = today or datetime.now(UTC).date()
    now = (today.year, (today.month + 2) // 3)
    quarters = [
        (y, q)
        for y in range(FIRST_YEAR, now[0] + 1)
        for q in range(1, 5)
        if (y, q) <= now
    ]
    rows = [row for y, q in quarters for row in notices(edgar, y, q)]
    tickers = {c["cik_str"]: c["ticker"] for c in edgar.companies()}
    path.unlink(missing_ok=True)
    (root / "companies.jsonl").unlink(missing_ok=True)
    for row in ordinary:
        append_row(root / "companies.jsonl", row)
    by_year: dict[str, dict[str, set[int]]] = {}
    for row in rows:
        year = by_year.setdefault(row["filed"][:4], {"all": set(), "listed": set()})
        year["all"].add(row["cik"])
        if row["cik"] in tickers:
            year["listed"].add(row["cik"])
            append_row(path, row | {"ticker": tickers[row["cik"]]})
    report = {
        "companies": len(ordinary),
        "filings": len(read_rows(path)),
        "late_companies": {
            year: {key: len(found) for key, found in parts.items()}
            for year, parts in sorted(by_year.items())
        },
    }
    done.write_text(json.dumps(report, indent=2) + "\n")
    return report


def save_prices(root: Path) -> dict:
    """Freeze prices of late and ordinary companies. Skip those too small to count."""
    ordinary = {row["ticker"] for row in read_rows(root / "companies.jsonl")}
    floor = min(least for _, least, _ in TIERS)
    return earnings.save_prices(root, extra=ordinary, floor=floor)


def too_late(edgar: Edgar, rows: list[dict], limit: int = 20) -> list[str]:
    """Check that the index never dates a notice before it became public."""
    wrong = []
    for row in rows[:: max(1, len(rows) // limit)][:limit]:
        folder = f"{row['cik']}/{row['accession'].replace('-', '')}"
        filing = Filing(
            cik=row["cik"],
            ticker=row["ticker"],
            accession=row["accession"],
            accepted=row["filed"],
            items=(),
            url=f"{ARCHIVES}/data/{folder}/{row['accession']}.txt",
        )
        if str(edgar.header_time(filing).date()) > row["filed"]:
            wrong.append(row["accession"])
    return wrong


def events(
    data: dict[str, np.ndarray], rows: list[dict], index: pd.DatetimeIndex
) -> pd.DataFrame:
    """The first notice in a year, bought or sold at the open after its filing date."""
    tier, names = groups(data["dollars"]), {n: i for i, n in enumerate(data["names"])}
    last: dict[str, date] = {}
    found = []
    for row in sorted(rows, key=lambda r: (r["filed"], r["accession"])):
        name, filed = row["ticker"], date.fromisoformat(row["filed"])
        before = last.get(name)
        last[name] = filed
        if before and filed - before <= QUIET:
            continue
        # The index has no hour, so wait for the next day's open.
        at = int(index.searchsorted(pd.Timestamp(filed), side="right")) - 1
        column = names.get(name)
        if at < 0 or at + 1 >= len(index) or column is None or tier[at, column] < 0:
            continue
        found.append((name, column, at, index[at], tier[at, column], row["form"]))
    columns = ["ticker", "column", "at", "session", "tier", "kind"]
    return pd.DataFrame(found, columns=columns)


def measure(root: Path) -> dict:
    index = pd.DatetimeIndex(frozen_sessions(root))
    rows = read_rows(root / "filings.jsonl")
    companies = read_rows(root / "companies.jsonl")
    digest = hashlib.sha256((root / "filings.jsonl").read_bytes())
    digest.update((root / "companies.jsonl").read_bytes())
    frames = {}
    for path in sorted((root / "prices").glob("*.csv")):
        digest.update(path.name.encode() + path.read_bytes())
        frames[path.stem] = pd.read_csv(path, index_col=0, parse_dates=True)
    data = panels(frames, index)
    ordinary = np.isin(data["names"], [row["ticker"] for row in companies])
    table = events(data, rows, index)
    split = pd.Timestamp(SPLIT)
    dropped: Counter = Counter()
    ignored: Counter = Counter()

    def part(chosen: pd.DataFrame, horizon: int = PRIMARY) -> dict:
        return summarize(edges(data, chosen, horizon, ignored, ordinary), "Q")

    edge = edges(data, table, PRIMARY, dropped, ordinary)
    main = {
        "all": summarize(edge, "Q"),
        "before_2021": summarize(edge[edge.index < split], "Q"),
        "from_2021": summarize(edge[edge.index >= split], "Q"),
    }
    return {
        "through": str(index[-1].date()),
        "inputs": digest.hexdigest(),
        "stocks": len(data["names"]),
        "compared_with": int(ordinary.sum()),
        "events": table["kind"].value_counts().to_dict(),
        "horizons": {str(PRIMARY): main}
        | {str(h): {"all": part(table, h)} for h in earnings.HORIZONS if h != PRIMARY},
        "dropped": dict(dropped),
        "by_group": {
            name: part(table[table["tier"] == number])
            for number, (name, _, _) in enumerate(TIERS)
        },
        "compare": {form: part(table[table["kind"] == form]) for form in FORMS},
        "verdict": crowd.verdict(*main.values(), small=SMALL_EDGE_BP),
    }
