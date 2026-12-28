"""Save filings of one kind as text rows, resuming where a run stopped."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from .edgar import Edgar, Filing


def read_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf8").splitlines()]


def append_row(path: Path, row: dict) -> None:
    with path.open("a", encoding="utf8") as out:
        out.write(json.dumps(row) + "\n")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else {}


def write_whole(path: Path, text: str) -> None:
    """A run that dies while writing must not leave a half file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.part")
    part.write_text(text, encoding="utf8")
    part.replace(path)


def gather(
    edgar: Edgar,
    root: Path,
    *,
    item: str | None,
    start: date,
    count: int,
    step: int = 1,
    archive: bool = True,
    skip: frozenset[int] = frozenset(),
    extra: Callable[[Filing], dict[str, Any]] = lambda filing: {},
) -> int:
    """Save the 8-Ks of active companies, all or with one item.

    Skipped companies are removed before every `step`-th one is taken.

    Return the number of companies used.
    """
    root.mkdir(parents=True, exist_ok=True)
    path, done_path = root / "filings.jsonl", root / "companies.jsonl"
    seen = {row["accession"] for row in read_rows(path)}
    done = {row["cik"] for row in read_rows(done_path)}
    used = sum(row["used"] for row in read_rows(done_path))
    recent = (datetime.now(UTC) - timedelta(days=730)).date().isoformat()
    listed = [c for c in edgar.companies() if c["cik_str"] not in skip]
    for company in listed[::step]:
        if used >= count:
            break
        cik, ticker = company["cik_str"], company["ticker"]
        if cik in done:
            continue
        filings = list(edgar.filings(cik, ticker, archive=archive))
        # Foreign issuers use another form, and funds file few of these.
        active = any(f.accepted[:10] >= recent for f in filings)
        for f in filings if active else []:
            if (item and item not in f.items) or f.accepted[:10] < start.isoformat():
                continue
            if f.accession not in seen:
                append_row(path, json.loads(f.model_dump_json()) | extra(f))
        used += active
        append_row(done_path, {"cik": cik, "ticker": ticker, "used": active})
    return used
