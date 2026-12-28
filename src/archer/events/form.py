"""Judge an idea about dated filings from a short form, without code of its own.

The rules are fixed in docs/test-forms.md, before the first form was judged.
"""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
import pandas as pd
from pydantic import Field

from ..companies.score import sector
from ..records import Contract, Identifier, load_object
from . import bench, earnings, fair, late
from .edgar import Edgar
from .files import read_rows, write_whole
from .prices import broken

# The older years search, the recent ones confirm. `fair` calls the recent ones first.
RECENT, OLDER = fair.PARTS
# The earliest date that is kept. It shows whether a filing of 2004 is a new one.
SINCE = "2003-01-01"
# Kinds whose recent years earlier studies looked at.
USED = frozenset({"NT 10-K", "NT 10-Q", "8-K 2.02", "SC TO-I", "10-K", "10-Q"})
# Trades by insiders and notes sold daily by banks would fill the disk. Letters of the
# SEC and answers to them carry a date weeks before they become public.
LEFT_OUT = re.compile(
    r"(3|4|5|144|424B2|424B3|FWP|13F-\w+|N-\w+|497\w*|CORRESP|UPLOAD|LETTER|DRS\w*)(/A)?"
)
ITEM = re.compile(r"\d\.\d\d")
# Stocks below the common test's smallest group. They are counted and never judged.
TINY, TINY_FLOOR = "tiny", 2e5
# The catalogue counts a filing if the company filed none of its kind so shortly before.
QUIET = 91
FEWEST = 300
# Counted besides the single kinds: the sign of the late reports, as it was studied.
MERGED = {"late notice, first in a year": (late.FORMS, late.QUIET.days)}
# How well old cases have to be found again. See docs/test-forms.md.
FOUND, NEAR, CLOSE, APART = 0.95, 0.95, 0.01, 0.005
DRAWS = 5000


class Form(Contract):
    """Everything that is decided about a test before it runs."""

    name: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
    registered: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    question: Identifier
    why: Identifier  # why the price does not show it yet
    signs: Annotated[
        dict[Identifier, Annotated[list[Identifier], Field(min_length=1)]],
        Field(min_length=1),
    ]
    quiet_days: Annotated[int, Field(ge=5, le=365)]
    hold: Literal[5, 21, 63]
    direction: Literal["buy", "avoid"] | None  # None lets the older years choose

    def fingerprint(self) -> str:
        """The same for every form that asks for the same test, whatever it is called."""
        asked = {
            "signs": sorted(sorted(set(kinds)) for kinds in self.signs.values()),
            "quiet_days": self.quiet_days,
            "hold": self.hold,
            "direction": self.direction,
        }
        return hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()


def read_form(path: Path) -> Form:
    form = Form.model_validate(load_object(path.read_bytes()))
    date.fromisoformat(form.registered)
    if form.name != path.stem:
        raise ValueError(f"The form {path.name} calls itself {form.name}.")
    return form


# The filings of every company.


def kinds_of(form: str, items: str) -> list[str]:
    """What a filing counts as. An event report counts once for each of its items."""
    if form == "8-K":
        return [f"8-K {item}" for item in items.split(",") if ITEM.fullmatch(item)]
    return [] if LEFT_OUT.fullmatch(form) else [form]


def _page(edgar: Edgar, company: dict) -> dict:
    """The industry of one company and the days of all its filings."""
    page = edgar.about(company["cik"])
    days: dict[str, set[str]] = {}
    for table in edgar.lists(page):
        rows = zip(table["form"], table["filingDate"], table["items"], strict=True)
        for form, filed, items in rows:
            if filed >= SINCE:
                for kind in kinds_of(form, items):
                    days.setdefault(kind, set()).add(filed)
    filings = {kind: sorted(found) for kind, found in sorted(days.items())}
    return fair.described(company, page["sic"], None) | {"filings": filings}


def read_pages(
    edgar: Edgar, root: Path, *, until: Callable[[], bool] = lambda: False
) -> dict:
    """Save the pages of all companies with prices. Safe to stop and repeat."""
    return fair.describe(edgar, root, until=until, read=_page)


def _pages(root: Path) -> list[dict]:
    """The page of every company with prices. Too many bad ones stop everything."""
    pages = {row["cik"]: row for row in read_rows(root / "industries.jsonl")}
    companies = fair.priced_companies(root)
    if left := sum(c["cik"] not in pages for c in companies):
        raise ValueError(f"Read the pages to their end first: {left} are left.")
    rows = [pages[c["cik"]] for c in companies]
    fair.refuse_unusable(rows, len(rows), ValueError)
    return rows


def cases(pages: Iterable[dict], kinds: Collection[str], quiet: int) -> pd.DataFrame:
    """Each day on which a company filed one of these kinds, and none of them in the
    `quiet` days before. A filing that does not count still ends the quiet."""
    found = []
    for page in pages:
        filings = page.get("filings", {})
        before = None
        for day in sorted({day for kind in kinds for day in filings.get(kind, [])}):
            filed = date.fromisoformat(day)
            if before is None or (filed - before).days > quiet:
                found.append((page["ticker"], day))
            before = filed
    return pd.DataFrame(found, columns=["ticker", "filed"])


# One table of the whole market.


def catalogue(root: Path) -> dict:
    """Count the cases of every kind by year and trading group. No return is used.

    It also saves which stocks ever traded enough for a test, and what the data was.
    """
    pages = _pages(root)
    index = pd.DatetimeIndex(earnings.frozen_sessions(root, fair.PRICES_FROM))
    floors = [(name, floor) for name, floor, _ in earnings.TIERS]
    floors.append((TINY, TINY_FLOOR))
    digest, liquid = hashlib.sha256(), []
    counts: dict[str, Counter] = {}
    by_ticker = {page["ticker"]: page for page in pages}
    for path in fair.price_files(root):
        content = path.read_bytes()
        digest.update(path.name.encode() + content)
        frame = next(iter(fair.load([path], index[0], date.max).values()), None)
        if frame is None:
            continue
        if path.stem == earnings.MARKET or earnings.usual(frame) >= fair.FLOOR:
            liquid.append(path.stem)
        page = by_ticker.get(path.stem)
        if page is None or page["fund"]:
            continue
        usual = _usual_dollars(frame.reindex(index))
        wanted = {kind: ([kind], QUIET) for kind in page.get("filings", {})} | MERGED
        for kind, (kinds, quiet) in wanted.items():
            found = _placed(cases([page], kinds, quiet), index, OLDER[1], date.max)
            for filed, at in zip(found["filed"], found["at"], strict=True):
                group = next((n for n, floor in floors if usual[at] >= floor), None)
                if group:
                    counts.setdefault(kind, Counter())[filed[:4], group] += 1
    for name in ("companies.jsonl", "industries.jsonl", "through.txt"):
        digest.update(name.encode() + (root / name).read_bytes())
    write_whole(root / "liquid.json", json.dumps(sorted(liquid)))
    years = [str(year) for year in range(OLDER[1].year, index[-1].year + 1)]
    return {
        "through": str(index[-1].date()),
        "inputs": digest.hexdigest(),
        "companies": len(pages),
        "quiet_days": QUIET,
        "years": years,
        "kinds": {
            kind: {
                name: [found[year, name] for year in years] for name, _ in floors[::-1]
            }
            for kind, found in sorted(counts.items())
            if found.total() >= FEWEST
        },
    }


def _usual_dollars(frame: pd.DataFrame) -> np.ndarray:
    """What was traded on a usual day before each session, as the common test sees it."""
    good = pd.Series(earnings.usable(frame) & ~broken(frame), index=frame.index)
    dollars = (frame["Close"] * frame["Volume"]).where(good)
    whole = good.rolling(earnings.PAST + 2).sum().eq(earnings.PAST + 2)
    return dollars.rolling(earnings.PAST).median().shift(1).where(whole).to_numpy()


def _placed(
    found: pd.DataFrame, index: pd.DatetimeIndex, first: date, last: date
) -> pd.DataFrame:
    """The cases filed within these years. `at` is the last session up to that day."""
    last = min(last, index[-1].date())
    inside = found["filed"].between(str(first), str(last))
    table = found[inside].reset_index(drop=True)
    filed = pd.DatetimeIndex(table["filed"])
    table["at"] = index.searchsorted(filed, side="right").astype(np.int64) - 1
    if (table["at"] < 0).any():
        raise ValueError("A filing is older than the prices.")
    # Two filings on one weekend meet the same open.
    return table.drop_duplicates(["ticker", "at"], ignore_index=True)


class _Market:
    """The returns beyond similar stocks in the older or the recent years."""

    def __init__(self, root: Path, pages: list[dict], part: tuple, hold: int) -> None:
        _, self.first, self.last, start, end = part
        sessions = earnings.frozen_sessions(root, fair.PRICES_FROM)
        self.index = pd.DatetimeIndex([day for day in sessions if start <= day <= end])
        liquid = set(json.loads((root / "liquid.json").read_text()))
        paths = [path for path in fair.price_files(root) if path.stem in liquid]
        funds = {page["ticker"] for page in pages if page["fund"]}
        sectors = {p["ticker"]: sector(p["sic"]) for p in pages if p["sic"]}
        frames = fair.load(paths, start, end)
        _, self.data = fair.compared(frames, self.index, funds, sectors, [hold])
        self.hold = hold

    def place(self, found: pd.DataFrame) -> pd.DataFrame:
        return _placed(found, self.index, self.first, self.last)

    def values(self, found: pd.DataFrame) -> pd.DataFrame:
        """The usable cases with their returns, and the day of the last known close."""
        plan = bench.Plan("avoid", horizon=self.hold)
        chosen = self.place(found)[["ticker", "at"]]
        table = bench.values(chosen, self.data, self.index, plan)
        return table.assign(session=self.index[table["at"]].strftime("%Y-%m-%d"))

    def judge(self, found: pd.DataFrame, direction: Literal["buy", "avoid"]) -> dict:
        plan = bench.Plan(direction, horizon=self.hold)
        chosen = self.place(found)[["ticker", "at"]]
        return bench.judge(chosen, self.data, self.index, plan, draws=DRAWS)


# The engine has to find an old result again before it may look for a new one.


def prove(root: Path, kept: Path) -> dict:
    """Measure the late notices of a finished study again, and compare case by case.

    `kept` is the list that the study saved. A difference that is too large raises.
    """
    pages = _pages(root)
    found = cases(pages, late.FORMS, late.QUIET.days)
    old = pd.read_csv(kept)
    old = old[old["beyond_similar"].notna()]
    report = {}
    for part in (OLDER, RECENT):
        theirs = old[old["part"] == part[0]].set_index(["ticker", "session"])
        ours = _Market(root, pages, part, fair.HOLD).values(found)
        ours = ours[ours["session"] <= theirs.index.get_level_values("session").max()]
        ours = ours.set_index(["ticker", "session"])["value"]
        both = theirs.index.intersection(ours.index)
        gap = (ours[both] - theirs.loc[both, "beyond_similar"]).abs()
        line = {
            "old": len(theirs),
            "new": len(ours),
            "shared": len(both),
            "near": round(float((gap <= CLOSE).mean()), 4),
            "old_bp": round(1e4 * float(theirs["beyond_similar"].mean()), 1),
            "new_bp": round(1e4 * float(ours.mean()), 1),
        }
        report["older" if part is OLDER else "recent"] = line
        if (
            line["shared"] < FOUND * max(line["old"], line["new"])
            or line["near"] < NEAR
            or abs(line["new_bp"] - line["old_bp"]) > 1e4 * APART
        ):
            raise ValueError(f"The engine does not find the old result again: {line}")
    return report


# The test itself.


def refuse_repeat(form: Form, earlier: dict[str, dict]) -> None:
    """A form runs once, whatever it is called. `earlier` holds results by name."""
    mark = form.fingerprint()
    for name, report in earlier.items():
        if report["fingerprint"] == mark:
            raise ValueError(f"This is the same test as {name}.")


def run(root: Path, form: Form, earlier: dict[str, dict]) -> dict:
    """Judge the signs of a form, with the results of all earlier forms at hand."""
    refuse_repeat(form, earlier)
    pages = _pages(root)
    found = {
        sign: cases(pages, kinds, form.quiet_days) for sign, kinds in form.signs.items()
    }
    used = USED.union(*(report["opened_kinds"] for report in earlier.values()))
    seen = {sign for sign, kinds in form.signs.items() if used & set(kinds)}
    judged = decide(root, form, found, seen)
    opened = {kind for sign in judged["opened"] for kind in form.signs[sign]}
    return {
        "form": form.model_dump(),
        "fingerprint": form.fingerprint(),
        "opened_kinds": sorted(opened),
    } | judged


def decide(
    root: Path, form: Form, found: dict[str, pd.DataFrame], seen: Collection[str] = ()
) -> dict:
    """Judge lists of `ticker` and `filed`, wherever they come from.

    The recent years are read only for signs that passed the older ones. `seen` names
    the signs whose recent years were used before.
    """
    pages = _pages(root)
    market = _Market(root, pages, OLDER, form.hold)
    signs = {}
    for sign, listed in found.items():
        way = form.direction or _way(market.values(listed)["value"])
        older = market.judge(listed, way)
        signs[sign] = {"direction": way, "older": older, "recent": None}
    del market
    chosen = [s for s, line in signs.items() if line["older"]["verdict"] == "pass"]
    limit = bench.LUCK / max(1, len(chosen))
    if chosen:
        market = _Market(root, pages, RECENT, form.hold)
        for sign in chosen:
            line = signs[sign]
            line["recent"] = market.judge(found[sign], line["direction"])
    for sign, line in signs.items():
        line["verdict"] = _verdict(line, limit, sign in seen)
    return {
        "verdict": _together([line["verdict"] for line in signs.values()]),
        "signs": signs,
        "opened": chosen,
        "limit": limit,
        "tries": bench.ATTEMPTS,
    }


def _way(values: pd.Series) -> Literal["buy", "avoid"]:
    return "buy" if values.mean() > 0 else "avoid"


def _verdict(line: dict, limit: float, seen: bool) -> str:
    older, recent = line["older"], line["recent"]
    if recent is None:
        few = older["verdict"] == "too few events"
        return "too few events" if few else "nothing found"
    if recent["verdict"] != "pass" or recent["luck"] > limit:
        return "not repeated"
    return "lead" if seen else "pass"


def _together(verdicts: list[str]) -> str:
    """The verdict of the whole form."""
    for verdict in ("pass", "lead"):
        if verdict in verdicts:
            return verdict
    if "not repeated" in verdicts:
        return "inconclusive"
    return "fail" if "nothing found" in verdicts else "too few events"
