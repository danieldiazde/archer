"""What listed companies told the SEC in the past week, against the year before."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import requests

from ..events.edgar import NEW_YORK, Edgar, available, document_url

WEEK = timedelta(days=7)
WEEKS = 52
YEAR = WEEKS * WEEK
FEWEST = 3
# Below this many filings in a year there is no usual week to compare with.
RARE = 5
EXAMPLES = 3
# Company pages that fail one after another mean that the SEC is down.
DOWN = 5
MOST_FAILED = 0.10
NOTE = (
    "Weeks count companies, because one company often files the same form many times. A "
    "kind is flagged if more companies filed it than in any of the 52 weeks before. Many "
    "kinds follow the calendar, so compare a flag with the same season of last year. "
    "Some kinds, such as SC 13D, are filed by others about a company."
)


def count(
    edgar: Edgar,
    companies: list[dict],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Filings of each kind in the 7 days before today, and in the 52 weeks before."""
    today = clock().astimezone(NEW_YORK).date()
    week = today - WEEK
    since = week - YEAR
    owners: dict[int, dict] = {}
    for row in companies:
        owners.setdefault(int(row["cik"]), row)
    if not owners:
        raise ValueError("No companies to look at.")
    filed: dict[str, list[tuple[datetime, int, dict]]] = {}
    failed = cut_short = in_a_row = 0
    for cik, owner in owners.items():
        try:
            found = _recent(edgar, cik, since, today)
            in_a_row = 0
        except (
            requests.RequestException,
            KeyError,
            TypeError,
            ValueError,
            IndexError,
        ) as exc:
            failed += 1
            status = getattr(getattr(exc, "response", None), "status_code", None)
            in_a_row = 0 if status == 404 else in_a_row + 1
            if in_a_row >= DOWN or failed > MOST_FAILED * len(owners):
                raise RuntimeError("The SEC does not answer as expected.") from exc
            continue
        if found is None:
            cut_short += 1
            continue
        for kind, accepted, url in found:
            example = {
                "ticker": owner["ticker"],
                "name": owner["name"],
                "accepted": accepted.isoformat(),
                "url": url,
            }
            filed.setdefault(kind, []).append((accepted, cik, example))
    counted = len(owners) - failed - cut_short
    if not counted:
        raise ValueError("No company has a year of filings.")
    kinds, rare, looked_at = [], [], 0
    for kind, rows in sorted(filed.items()):
        rows.sort(key=lambda row: (row[0], row[2]["ticker"]), reverse=True)
        this_week, before = [], []
        for row in rows:
            new = row[0].astimezone(NEW_YORK).date() >= week
            (this_week if new else before).append(row)
        last_year, now = len(before), len({row[1] for row in this_week})
        weeks: list[set[int]] = [set() for _ in range(WEEKS)]
        for accepted, cik, _ in before:
            weeks[(accepted.astimezone(NEW_YORK).date() - since) // WEEK].add(cik)
        busiest = max(map(len, weeks))
        flagged = False
        if last_year >= RARE:
            looked_at += 1
            flagged = now >= FEWEST and now > busiest
        line = {
            "kind": kind,
            "last_year": last_year,
            "companies": len({row[1] for row in before}),
            "this_week": now,
            "usual_week": round(sum(map(len, weeks)) / WEEKS, 2),
            "busiest_week": busiest,
            "flagged": flagged,
        }
        examples = [row[2] for row in this_week[:EXAMPLES]]
        if flagged:
            line["examples"] = examples
        kinds.append(line)
        if now and last_year < RARE:
            rare.append(
                {
                    "kind": kind,
                    "last_year": last_year,
                    "this_week": now,
                    "examples": examples,
                }
            )
    return {
        "from": str(week),
        "to": str(today - timedelta(days=1)),
        "companies_counted": counted,
        "failed": failed,
        "cut_short": cut_short,
        "looked_at": looked_at,
        # Without a change, each of the 53 weeks is equally likely to be the busiest.
        "by_luck": round(looked_at / (WEEKS + 1), 1),
        "kinds": kinds,
        "rare": rare,
        "note": NOTE,
    }


def _recent(
    edgar: Edgar, cik: int, since: date, today: date
) -> list[tuple[str, datetime, str]] | None:
    """Kind, time and address of each filing from `since` to the start of today, or
    None if the company's list does not reach back that far."""
    pages = edgar.about(cik)["filings"]
    recent = pages["recent"]
    found, oldest = [], None
    for form, items, stamp, accession, document in zip(
        recent["form"],
        recent["items"],
        recent["acceptanceDateTime"],
        recent["accessionNumber"],
        recent["primaryDocument"],
        strict=True,
    ):
        accepted = available(stamp)
        day = accepted.astimezone(NEW_YORK).date()
        oldest = day if oldest is None else min(oldest, day)
        if not since <= day < today:
            continue
        url = document_url(cik, accession, document)
        kinds = [form]
        if form in ("8-K", "8-K/A"):
            named = sorted({item for item in items.split(",") if item})
            kinds = [f"{form} {item}" for item in named] or kinds
        found += [(kind, accepted, url) for kind in kinds]
    # A company that files very much has older filings on further pages.
    if pages.get("files") and (oldest is None or oldest > since):
        return None
    return found
