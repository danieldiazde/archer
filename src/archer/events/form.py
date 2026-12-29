"""Judge an idea about dated filings from a short form, without code of its own.

The rules are fixed in docs/test-forms.md, before the first form was judged.
"""

import hashlib
import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal, Self

import numpy as np
import pandas as pd
from pydantic import Field, model_validator

from ..companies.score import sector
from ..records import Contract, Identifier, load_object
from . import bench, earnings, fair, late
from .edgar import NEW_YORK, Edgar, available
from .files import read_rows, write_whole
from .prices import broken

# The older years search, the recent ones confirm. `fair` calls the recent ones first.
RECENT, OLDER = fair.PARTS
# A test keeps the two apart: its older years end with the last price of 2014. So no day
# that helped to choose a sign also confirms it. The proof repeats an older study, which
# read four months more, and keeps the dates of that study.
SEARCH = (*OLDER[:4], OLDER[2])
# The earliest date that is kept. It shows whether a filing of 2004 is a new one.
SINCE = "2003-01-01"
# Kinds whose recent years earlier studies looked at.
USED = frozenset({"NT 10-K", "NT 10-Q", "8-K 2.02", "SC TO-I", "10-K", "10-Q"})
# Known signs, and for how many days after one of them another sign says nothing new.
KNOWN = {"NT 10-K": 91, "NT 10-Q": 91, "8-K 2.02": 0}
# Event reports have today's item numbers since this day. Nobody knows what came before.
ITEMS_SINCE = date(2004, 8, 23)
# Trades by insiders and notes sold daily by banks would fill the disk. Letters of the
# SEC and answers to them carry a date weeks before they become public.
LEFT_OUT = re.compile(
    r"(3|4|5|144|424B2|424B3|FWP|13F-\w+|N-\w+|497\w*|CORRESP|UPLOAD|LETTER|DRS\w*)(/A)?"
)
ITEM = re.compile(r"\d\.\d\d")
# Calendar days that cover a holding time with all its holidays, so that no two cases of
# one company overlap.
COVERS = {5: 11, 21: 34, 63: 96}
# Stocks below the common test's smallest group. They are counted and never judged.
TINY, TINY_FLOOR = "tiny", 2e5
# The catalogue counts a filing if the company filed none of its kind so shortly before.
QUIET = 120
FEWEST = 300
# How well old cases have to be found again. See docs/test-forms.md.
FOUND, NEAR, CLOSE, APART = 0.8, 0.95, 0.02, 0.005
DRAWS = 5000
# The item of an event report that only lists its attachments.
EXHIBITS = "8-K 9.01"
# Other filings are named if they came with so many of the cases.
OFTEN = 0.1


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
    quiet_days: Annotated[int, Field(le=365)]
    hold: Literal[5, 21, 63]
    direction: Literal["buy", "avoid"] | None  # None lets the older years choose

    @model_validator(mode="after")
    def _makes_sense(self) -> Self:
        if self.quiet_days < COVERS[self.hold]:
            raise ValueError(
                f"{self.hold} sessions need {COVERS[self.hold]} quiet days."
            )
        for kind in (kind for kinds in self.signs.values() for kind in kinds):
            item = kind.removeprefix("8-K ")
            if (item != kind and not ITEM.fullmatch(item)) or LEFT_OUT.fullmatch(kind):
                raise ValueError(f"{kind} is not a kind of filing that is collected.")
        if len({frozenset(kinds) for kinds in self.signs.values()}) < len(self.signs):
            raise ValueError("Two signs are the same.")
        return self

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
    """The industry of one company and the days of all its filings.

    Saved pages are not read again. After a change of what is saved here, the runner
    needs a new market folder.
    """
    page = edgar.about(company["cik"])
    days: dict[str, set[str]] = {}
    for table in edgar.lists(page):
        names = ("form", "filingDate", "items", "acceptanceDateTime")
        for form, filed, items, accepted in zip(*map(table.get, names), strict=True):
            for kind in kinds_of(form, items or "") if filed >= SINCE else []:
                days.setdefault(kind, set()).add(_public(filed, accepted))
    filings = {kind: sorted(found) for kind, found in sorted(days.items())}
    return fair.described(company, page["sic"], None) | {"filings": filings}


def _public(filed: str, accepted: str) -> str:
    """The day on which anyone could read it. The SEC grants some filings an earlier
    date than the day on which they came in."""
    if not accepted:
        return filed
    return max(filed, str(available(accepted).astimezone(NEW_YORK).date()))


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


def cases(
    pages: Iterable[dict],
    kinds: Collection[str],
    quiet: int,
    known: dict[str, int] = KNOWN,
) -> pd.DataFrame:
    """Each day on which a company filed one of these kinds, and none of them in the
    `quiet` days before. A filing that does not count still ends the quiet.

    A case soon after another sign that is already known does not count either.
    """
    found = [
        (page["ticker"], day)
        for page in pages
        for day in _new_days(page.get("filings", {}), kinds, quiet, known)
    ]
    return pd.DataFrame(found, columns=["ticker", "filed"])


def _new_days(
    filings: dict[str, list[str]], kinds: Collection[str], quiet: int, known: dict
) -> Iterator[str]:
    before = first = (
        ITEMS_SINCE if any(kind.startswith("8-K ") for kind in kinds) else None
    )
    known = {kind: days for kind, days in known.items() if kind not in kinds}
    for day in sorted({day for kind in kinds for day in filings.get(kind, [])}):
        filed = date.fromisoformat(day)
        if first and filed < first:
            continue
        if before is None or (filed - before).days > quiet:
            if not _explained(filings, filed, known):
                yield day
        before = filed


def _explained(filings: dict[str, list[str]], filed: date, known: dict) -> bool:
    return any(
        str(filed - timedelta(days=days)) <= day <= str(filed)
        for kind, days in known.items()
        for day in filings.get(kind, [])
    )


# One table of the whole market.


def catalogue(root: Path) -> dict:
    """Count the cases of every kind by year and trading group, twice: the candidates,
    and those that a test could use. Whether a return exists is asked, never its size.

    It also saves which stocks ever traded enough for a test, and what the data was.
    """
    pages = _pages(root)
    index = pd.DatetimeIndex(earnings.frozen_sessions(root, fair.PRICES_FROM))
    floors = [(name, floor) for name, floor, _ in earnings.TIERS]
    floors.append((TINY, TINY_FLOOR))
    digest, liquid, tables = hashlib.sha256(), [], []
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
        filings = page.get("filings", {})
        rows = [
            (path.stem, day, kind)
            for kind in filings
            for day in _new_days(filings, [kind], QUIET, KNOWN)
        ]
        found = pd.DataFrame(rows, columns=["ticker", "filed", "kind"])
        found = _placed(found, index, OLDER[1], date.max)
        usual = _usual_dollars(frame.reindex(index))[found["at"]]
        found["group"] = [
            next((n for n, floor in floors if x >= floor), None) for x in usual
        ]
        tables.append(found.dropna(subset="group"))
    for name in ("companies.jsonl", "industries.jsonl", "through.txt"):
        digest.update(name.encode() + (root / name).read_bytes())
    write_whole(root / "liquid.json", json.dumps(sorted(liquid)))
    placed = pd.concat(tables, ignore_index=True)
    size = placed.groupby("kind")["at"].transform("size")
    placed = placed[size >= FEWEST].reset_index(drop=True)
    years = [str(year) for year in range(OLDER[1].year, index[-1].year + 1)]
    usable = _usable(root, pages, placed, index)
    return {
        "through": str(index[-1].date()),
        "inputs": digest.hexdigest(),
        "companies": sum(not page["fund"] for page in pages),
        "quiet_days": QUIET,
        "years": years,
        "kinds": tables_of(placed, usable, by_ticker, years),
    }


def tables_of(
    placed: pd.DataFrame, usable: pd.DataFrame, pages: dict[str, dict], years: list[str]
) -> dict[str, dict]:
    """The numbers of each kind by trading group and year. `placed` has one row per
    candidate, and `usable` says for each of them and each holding time if it counts."""
    tested = [name for name, _, _ in earnings.TIERS[::-1]]
    kinds = sorted(placed["kind"].unique())

    def table(rows: pd.DataFrame, groups: list[str]) -> dict[str, list[int]]:
        count = Counter(zip(rows["filed"].str[:4], rows["group"], strict=True))
        return {name: [count[year, name] for year in years] for name in groups}

    result = {}
    for kind, rows in placed.groupby("kind"):
        first = _interrupted(rows, kind, kinds, pages)
        result[kind] = {
            "candidates": table(rows, [TINY, *tested]),
            "usable": {
                str(hold): table(rows[usable.loc[rows.index, hold]], tested)
                for hold in COVERS
            },
            # Groups without such a case are left out, to keep the file small.
            "interrupted": {
                other: table(rows.iloc[lost], sorted(set(rows["group"].iloc[lost])))
                for other, lost in first.items()
            },
        }
    return result


def _usable(
    root: Path, pages: list[dict], placed: pd.DataFrame, index: pd.DatetimeIndex
) -> pd.DataFrame:
    """Which cases a test can use, for each holding time: the whole return is known,
    ends within its part and has enough similar stocks to compare with."""
    kept = pd.DataFrame(False, index=placed.index, columns=list(COVERS))
    session = index[placed["at"]].strftime("%Y-%m-%d")
    case = pd.MultiIndex.from_arrays([placed["ticker"], session])
    for part in (SEARCH, RECENT):
        market = _Market(root, pages, part, *COVERS)
        inside = placed["filed"].between(str(market.first), str(market.last))
        filed = placed.loc[inside, ["ticker", "filed"]].drop_duplicates()
        for hold in COVERS:
            found = market.values(filed, hold)
            found = pd.MultiIndex.from_frame(found[["ticker", "session"]])
            kept[hold] |= inside & case.isin(found)
        del market
    return kept


def _interrupted(
    rows: pd.DataFrame, own: str, kinds: list[str], pages: dict[str, dict]
) -> dict[str, list[int]]:
    """For each other kind, the cases that are none if one sign holds both kinds,
    because the other one came in the quiet days before. If both came on the same day,
    the kind that is first in the alphabet keeps the case."""
    found: dict[str, list[int]] = {}
    for place, (ticker, day) in enumerate(
        zip(rows["ticker"], rows["filed"], strict=True)
    ):
        filings = pages[ticker]["filings"]
        since = str(date.fromisoformat(day) - timedelta(days=QUIET))
        for kind in kinds:
            if kind != own and (days := filings.get(kind)):
                last = (bisect_right if kind < own else bisect_left)(days, day) - 1
                if last >= 0 and days[last] >= since:
                    found.setdefault(kind, []).append(place)
    return found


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
    same = [name for name in table if name != "filed"]
    return table.drop_duplicates(same, ignore_index=True)


class _Market:
    """The returns beyond similar stocks in the older or the recent years."""

    def __init__(self, root: Path, pages: list[dict], part: tuple, *holds: int) -> None:
        _, self.first, self.last, start, end = part
        sessions = earnings.frozen_sessions(root, fair.PRICES_FROM)
        self.index = pd.DatetimeIndex([day for day in sessions if start <= day <= end])
        liquid = set(json.loads((root / "liquid.json").read_text()))
        paths = [path for path in fair.price_files(root) if path.stem in liquid]
        funds = {page["ticker"] for page in pages if page["fund"]}
        sectors = {p["ticker"]: sector(p["sic"]) for p in pages if p["sic"]}
        frames = fair.load(paths, start, end)
        _, self.data = fair.compared(frames, self.index, funds, sectors, holds)

    def place(self, found: pd.DataFrame) -> pd.DataFrame:
        return _placed(found, self.index, self.first, self.last)

    def values(self, found: pd.DataFrame, hold: int) -> pd.DataFrame:
        """The usable cases with their returns, and the day of the last known close."""
        plan = bench.Plan("avoid", horizon=hold)
        chosen = self.place(found)[["ticker", "at"]]
        table = bench.values(chosen, self.data, self.index, plan)
        return table.assign(session=self.index[table["at"]].strftime("%Y-%m-%d"))

    def judge(
        self, found: pd.DataFrame, hold: int, direction: str, luck: float
    ) -> dict:
        plan = bench.Plan(direction, horizon=hold, luck=luck)
        chosen = self.place(found)[["ticker", "at"]]
        return bench.judge(chosen, self.data, self.index, plan, draws=DRAWS)


# The engine has to find an old result again before it may look for a new one.


def prove(root: Path, kept: Path) -> dict:
    """Measure the late notices of a finished study again, and compare case by case.

    `kept` is the list that the study saved. A difference that is too large raises.
    Companies leave the SEC's list all the time, so only shared cases are compared.
    """
    pages = _pages(root)
    names = {page["ticker"]: page["cik"] for page in pages}
    found = cases(pages, late.FORMS, late.QUIET.days, known={})
    old = pd.read_csv(kept)
    old = old[old["beyond_similar"].notna()]
    report = {}
    for part in (OLDER, RECENT):
        theirs = old[old["part"] == part[0]].set_index(["cik", "session"])
        ours = _Market(root, pages, part, fair.HOLD).values(found, fair.HOLD)
        ours = ours[ours["session"] <= theirs.index.get_level_values("session").max()]
        # A company keeps its number at the SEC when its ticker changes.
        ours = ours.assign(cik=ours["ticker"].map(names))
        ours = ours.set_index(["cik", "session"])["value"]
        both = theirs.index.intersection(ours.index)
        before, now = theirs.loc[both, "beyond_similar"], ours[both]
        line = {
            "old": len(theirs),
            "new": len(ours),
            "shared": len(both),
            "near": round(float(((now - before).abs() <= CLOSE).mean()), 4),
            "old_bp": round(1e4 * float(before.mean()), 1),
            "new_bp": round(1e4 * float(now.mean()), 1),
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
    """Judge the signs of a form, with the results of all earlier forms at hand.

    The recent years are read only for signs that passed the older ones.
    """
    refuse_repeat(form, earlier)
    pages = _pages(root)
    companies = {page["ticker"]: page for page in pages if not page["fund"]}
    found = {
        sign: cases(companies.values(), kinds, form.quiet_days)
        for sign, kinds in form.signs.items()
    }
    _, first, last, *_ = SEARCH
    for sign, listed in found.items():
        # A misspelled kind or a gap in the data would use up the only run of the form.
        if not listed["filed"].between(str(first), str(last)).any():
            raise ValueError(f"{sign} has no case from {first.year} to {last.year}.")
    market = _Market(root, pages, SEARCH, form.hold)
    signs = {}
    for sign, listed in found.items():
        way = form.direction or _way(market.values(listed, form.hold)["value"])
        older = market.judge(listed, form.hold, way, bench.LUCK)
        signs[sign] = {"direction": way, "older": older, "recent": None}
    del market
    chosen = [s for s, line in signs.items() if line["older"]["verdict"] == "pass"]
    limit = bench.LUCK / max(1, len(chosen))
    if chosen:
        market = _Market(root, pages, RECENT, form.hold)
        for sign in chosen:
            line = signs[sign]
            line["recent"] = market.judge(
                found[sign], form.hold, line["direction"], limit
            )
            line["same_days"] = _same_days(found[sign], form.signs[sign], companies)
    used = USED.union(*(report["opened_kinds"] for report in earlier.values()))
    for sign, line in signs.items():
        line["verdict"] = _verdict(line, bool(used & set(form.signs[sign])))
    return {
        "form": form.model_dump(),
        "fingerprint": form.fingerprint(),
        "opened_kinds": sorted({kind for sign in chosen for kind in form.signs[sign]}),
        "verdict": _together([line["verdict"] for line in signs.values()]),
        "signs": signs,
        "opened": chosen,
        "limit": limit,
    }


def _way(values: pd.Series) -> Literal["buy", "avoid"]:
    return "buy" if values.mean() > 0 else "avoid"


def _same_days(
    found: pd.DataFrame, own: Collection[str], pages: dict[str, dict]
) -> dict[str, float]:
    """What else the companies filed on the days of a sign's cases, as shares of these
    cases. Nobody knows then which of the two mattered."""
    others = Counter(
        kind
        for ticker, day in found.itertuples(index=False, name=None)
        for kind, days in pages[ticker].get("filings", {}).items()
        if kind not in own and kind != EXHIBITS and day in days
    )
    shares = {kind: round(n / len(found), 2) for kind, n in others.most_common()}
    return {kind: share for kind, share in shares.items() if share >= OFTEN}


def _verdict(line: dict, seen: bool) -> str:
    older, recent = line["older"], line["recent"]
    if recent is None:
        few = older["verdict"] == "too few events"
        return "too few events" if few else "nothing found"
    if recent["verdict"] != "pass":
        return "not repeated"
    # Companies that are gone are missing, which makes risky signs look good.
    return "lead" if seen or line["direction"] == "buy" else "pass"


def _together(verdicts: list[str]) -> str:
    """The verdict of the whole form."""
    for verdict in ("pass", "lead"):
        if verdict in verdicts:
            return verdict
    if "not repeated" in verdicts:
        return "inconclusive"
    return "fail" if "nothing found" in verdicts else "too few events"
