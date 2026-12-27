"""Do the AI reader's answers about releases it has never seen predict returns?

The plan was fixed in docs/studies/unseen-releases.md before any release was read.
"""

import gzip
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Collection, Iterator
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..companies.score import sector
from ..data.daily import completed_sessions
from ..forecasts.earnings import BOTH, _answers, _filing
from ..reader.calls import ModelSpec
from ..reader.earnings import (
    QUESTIONS,
    SYSTEM,
    VERSION,
    Reading,
    prompt,
    score,
    series,
)
from ..reader.errand import Errand
from ..reader.models import HAIKU
from ..reader.release import Release, clean
from ..sessions import advance
from . import bench, crowd, earnings
from .edgar import NEW_YORK, Edgar, available, decision_session, on_exchange
from .files import append_row, read_rows

# The days are those of New York. The second season is cut further by the prices:
# only a release whose 21 sessions are over is judged.
SEASONS = {
    1: (date(2026, 7, 2), date(2026, 9, 30)),
    2: (date(2026, 10, 1), date(2026, 12, 31)),
}
# The first day on which a season may be collected. On January 1 the second one would
# hold releases from only eight weeks, the fewest that the common test accepts.
STARTS = {1: date(2026, 10, 1), 2: date(2027, 1, 12)}
ITEM = "2.02"
# Enough to see the filing that makes an early release of the season a repeat.
BEFORE = timedelta(days=45)
# The trend of similar stocks needs a year of prices before the first release.
PRICES_FROM = date(2025, 6, 2)
HOLD = 21
# Ranked over the whole season. Calendar quarters would split off its last releases,
# because a stock is bought after the second session.
PLAN = bench.Plan("ranking", horizon=HOLD, cell="Y", block="W", stretch=1)
DRAWS = 5000
# Below this share of releases with a score, the study is not measured.
ANSWERED = 0.8
# A leftover smaller than this is rounding, and must not rank anything.
DIGITS = 9
# The SEC publishes what arrives later than this in New York only on the next morning.
SAME_DAY_UNTIL = time(17, 30)


def _season(season: int, spec: ModelSpec = HAIKU) -> tuple[date, date]:
    if season not in SEASONS:
        raise ValueError(f"Unknown season: {season}.")
    first, last = SEASONS[season]
    if first <= spec.trained_through:
        raise ValueError("The model may already know what happened in this season.")
    return first, last


def _day(accepted: str) -> date:
    return available(accepted).astimezone(NEW_YORK).date()


def _write(path: Path, content: bytes) -> None:
    """Replace a file in one step, so that a stopped run leaves no half of it."""
    part = path.with_name(f"{path.name}.part")
    part.write_bytes(content)
    part.replace(path)


def _finished(root: Path, season: int, marker: str, step: str) -> dict:
    """What an earlier step reported when it ran to its end."""
    path = root / marker
    if not path.is_file():
        raise ValueError(f"Run {step} to its end first.")
    found = json.loads(path.read_text())
    if found["season"] != season:
        raise ValueError(f"This folder holds season {found['season']}.")
    return found


def collect(
    edgar: Edgar,
    root: Path,
    *,
    season: int,
    only: Collection[str] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Save the earnings filings of every listed company. Safe to stop and repeat."""
    first, last = _season(season)
    # A company is asked once, so asking early would lose its later releases.
    if clock().astimezone(NEW_YORK).date() < STARTS[season]:
        raise ValueError(f"Season {season} starts on {STARTS[season]}.")
    root.mkdir(parents=True, exist_ok=True)
    held = root / "season.txt"
    if held.exists() and held.read_text() != str(season):
        raise ValueError(f"This folder holds season {held.read_text()}.")
    held.write_text(str(season))
    # Later steps must not run on a part of the companies.
    for marker in ("collected.json", "priced.json"):
        (root / marker).unlink(missing_ok=True)
    listed = [c for c in edgar.listings() if on_exchange(c)]
    if only is not None:
        if unknown := set(only) - {c["ticker"] for c in listed}:
            raise ValueError(f"Not on the SEC's list: {sorted(unknown)}")
        listed = [c for c in listed if c["ticker"] in only]
    path, done_path = root / "filings.jsonl", root / "companies.jsonl"
    seen = {row["accession"] for row in read_rows(path)}
    done = {row["cik"] for row in read_rows(done_path)}
    for company in listed:
        cik, ticker = company["cik"], company["ticker"]
        if cik in done:
            continue
        try:
            page = edgar.about(cik)
        except requests.HTTPError as exc:
            if getattr(exc.response, "status_code", None) != 404:
                raise
            append_row(done_path, {"cik": cik, "ticker": ticker, "found": False})
            continue
        for f in edgar.filings(cik, ticker, archive=False, page=page):
            wanted_day = first - BEFORE <= _day(f.accepted) <= last
            if ITEM in f.items and wanted_day and f.accession not in seen:
                append_row(path, f.model_dump(mode="json"))
                seen.add(f.accession)
        row = {"cik": cik, "ticker": ticker, "found": True, "sic": page.get("sic")}
        append_row(done_path, row)
    companies = read_rows(done_path)
    report = {
        "season": season,
        "only": None if only is None else sorted(only),
        "companies": len(companies),
        "not_found": sum(not c["found"] for c in companies),
        "filings": len(read_rows(path)),
    }
    _write(root / "collected.json", json.dumps(report).encode())
    return report


def save_prices(
    root: Path,
    *,
    season: int,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Freeze the prices once, for the market and every company with a filing."""
    _, last = _season(season)
    _finished(root, season, "collected.json", "unseen-collect")
    if season == 1 and not (root / "through.txt").exists():
        # Every release of this season must get its full holding period. The last
        # one is bought two sessions after the season's last session.
        days = completed_sessions(PRICES_FROM, clock())
        final = max(day for day in days if day <= last)
        if days[-1 - earnings.SETTLED] < advance(final, HOLD + 1):
            raise ValueError("The month after the last release is not over yet.")
    saved = earnings.save_prices(root, clock=clock, start=PRICES_FROM)
    report = {"season": season} | saved
    _write(root / "priced.json", json.dumps(report).encode())
    return report


def _frames(root: Path) -> dict[str, pd.DataFrame]:
    return {
        path.stem: pd.read_csv(path, index_col=0, parse_dates=True)
        for path in sorted((root / "prices").glob("*.csv"))
    }


def _sessions(root: Path) -> tuple[date, ...]:
    return earnings.frozen_sessions(root, PRICES_FROM)


def _kept(rows: list[dict], sessions: tuple[date, ...]) -> dict[tuple, dict]:
    """The filing behind each line of `earnings.events`, by ticker and decision day.

    It repeats that function's rule for repeats, so both pick the same filing.
    """
    found: dict[tuple, dict] = {}
    previous: dict[str, datetime] = {}
    for row in sorted(rows, key=lambda r: available(r["accepted"])):
        ticker, known = row["ticker"], available(row["accepted"])
        if ticker in previous and known - previous[ticker] <= earnings.REPEAT:
            continue
        day = decision_session(known, sessions)
        if day is None:
            continue
        previous[ticker] = known
        found.setdefault((ticker, day), row)
    return found


def lines(root: Path, season: int) -> tuple[pd.DataFrame, Counter]:
    """The releases of a season that can be judged, and why others cannot.

    The counts of the shared rule also cover the filings from before the season.
    """
    first, last = _season(season)
    _finished(root, season, "priced.json", "unseen-prices")
    rows = read_rows(root / "filings.jsonl")
    sessions = _sessions(root)
    dropped: Counter = Counter()
    table = earnings.events(rows, _frames(root), sessions, dropped)
    kept = _kept(rows, sessions)
    # A line's row is one session after its decision day.
    filings = [
        kept[ticker, sessions[at - 1]]
        for ticker, at in zip(table["ticker"], table["at"], strict=True)
    ]
    table = table.assign(
        accession=[f["accession"] for f in filings],
        known=[available(f["accepted"]) for f in filings],
        first=table["at"] - 1,
    )
    days = [_day(f["accepted"]) for f in filings]
    inside = np.array([first <= day <= last for day in days], dtype=bool)
    known = table[str(HOLD)].notna().to_numpy()
    for reason, hit in (
        ("outside the season", ~inside),
        (f"no known {HOLD}-session return", inside & ~known),
    ):
        if hit.any():
            dropped[reason] += int(hit.sum())
    return table[inside & known].reset_index(drop=True), dropped


def _text_path(root: Path, accession: str) -> Path:
    return root / "texts" / f"{accession}.json.gz"


def save_texts(edgar: Edgar, root: Path, *, season: int) -> dict:
    """Save the visible text of each press release. Safe to stop and repeat."""
    table, _ = lines(root, season)
    (root / "texts").mkdir(exist_ok=True)
    rows = {r["accession"]: r for r in read_rows(root / "filings.jsonl")}
    for accession in table["accession"]:
        path = _text_path(root, accession)
        if path.exists():
            continue
        try:
            page = edgar.exhibit(_filing(rows[accession]))
        except requests.HTTPError as exc:
            if getattr(exc.response, "status_code", None) != 404:
                raise
            page = None
        if page is None:
            found = {"text": None, "hidden": 0, "orders": False}
        else:
            release = clean(page)
            found = {
                "text": release.text,
                "hidden": release.hidden,
                "orders": release.orders,
            }
        _write(path, gzip.compress(json.dumps(found).encode()))
    saved = [_release(root, accession) for accession in table["accession"]]
    return {"releases": len(saved), "without_attachment": saved.count(None)}


def _release(root: Path, accession: str) -> Release | None:
    path = _text_path(root, accession)
    if not path.is_file():
        raise ValueError(f"No saved text for {accession}. Run unseen-texts.")
    found = json.loads(gzip.decompress(path.read_bytes()))
    return None if found["text"] is None else Release(**found)


def _prompts(
    root: Path, table: pd.DataFrame, spec: ModelSpec
) -> tuple[dict[str, tuple[Release, str]], Counter]:
    """Each release that can be asked with the text to send, in the order of reading."""
    rows = {r["accession"]: r for r in read_rows(root / "filings.jsonl")}
    found, dropped = {}, Counter()
    # An order that ignores dates, so that an early stop favors none.
    order = sorted(
        table["accession"], key=lambda a: hashlib.sha256(a.encode()).digest()
    )
    for accession in order:
        release = _release(root, accession)
        if release is None:
            dropped["no press release attached"] += 1
            continue
        published = available(rows[accession]["accepted"]).astimezone(NEW_YORK)
        try:
            found[accession] = release, prompt(release, published, spec)
        except ValueError as exc:
            dropped[str(exc)] += 1
    return found, dropped


def wanted(root: Path, season: int, spec: ModelSpec) -> Iterator[tuple[str, str, str]]:
    """What the errand asks: the accession number, the instructions and the release."""
    _season(season, spec)
    table, _ = lines(root, season)
    for accession, (_, framed) in _prompts(root, table, spec)[0].items():
        yield accession, SYSTEM, framed


def _readings(
    prompts: dict[str, tuple[Release, str]], errand: Errand, spec: ModelSpec
) -> tuple[dict[str, Reading], Counter]:
    found, dropped = {}, Counter()
    for accession, (release, framed) in prompts.items():
        key = errand.calls.key(spec, SYSTEM, framed)
        raw = errand.calls.saved(key)
        if raw is not None:
            cost = sum(r["usd"] for r in errand.calls.rows if r["key"] == key)
            found[accession] = score(raw, release, spec, cost)
        elif key in errand.closed:
            # The rest of a reason can repeat what the model wrote.
            dropped[f"refused: {errand.closed[key].split(':')[0]}"] += 1
        else:
            dropped["no answer yet"] += 1
    return found, dropped


def readings(
    root: Path, season: int, errand: Errand, spec: ModelSpec
) -> tuple[dict[str, Reading], Counter]:
    """The scored answers by accession number, and why other releases have none."""
    _season(season, spec)
    table, _ = lines(root, season)
    prompts, unasked = _prompts(root, table, spec)
    found, unanswered = _readings(prompts, errand, spec)
    return found, unasked + unanswered


def _signals(table: pd.DataFrame, values: list, at: str = "at") -> pd.DataFrame:
    """The lines that have a finite value, as the common test wants them."""
    numbers = np.array([np.nan if v is None else v for v in values], dtype=float)
    keep = np.isfinite(numbers)
    return pd.DataFrame(
        {
            "ticker": table["ticker"].to_numpy()[keep],
            "at": table[at].to_numpy(dtype=np.int64)[keep],
            "score": numbers[keep],
        }
    )


def _beyond(
    signals: pd.DataFrame,
    reaction: np.ndarray,
    data: dict[str, np.ndarray],
    index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """Each score less what a straight line through the reaction explains, fitted
    within one trading group and period."""
    at = signals["at"].to_numpy()
    column = pd.Index(data["names"]).get_indexer(signals["ticker"])
    keys = [
        crowd.groups(data["dollars"])[at, column],
        index.to_period(PLAN.cell).asi8[at],
    ]
    table = pd.DataFrame({"score": signals["score"].to_numpy(), "reaction": reaction})
    cells = table.groupby(keys)
    places = (cells.rank() - 0.5) / cells.transform("count")
    left = np.zeros(len(table))
    for rows in cells.indices.values():
        x, y = places["reaction"].to_numpy()[rows], places["score"].to_numpy()[rows]
        design = np.column_stack([np.ones(len(rows)), x])
        left[rows] = y - design @ np.linalg.lstsq(design, y)[0]
    return signals.assign(score=left.round(DIGITS))


def _openings(
    table: pd.DataFrame, frames: dict[str, pd.DataFrame], index: pd.DatetimeIndex
) -> tuple[np.ndarray, np.ndarray]:
    """What stands at the first open after each release: how far the stock opened from
    its last close, less the index, and whether the release was out by the evening
    before."""

    def jumps(name: str) -> np.ndarray:
        frame = frames[name].reindex(index)
        factor = frame["Adj Close"] / frame["Close"]
        opened = np.log(frame["Open"] * factor).shift(-1)
        return (opened - np.log(frame["Adj Close"])).to_numpy()

    market = jumps(earnings.MARKET)
    each = {name: jumps(name) for name in table["ticker"].unique()}
    first = table["first"].to_numpy(dtype=np.int64)
    jump = [
        each[name][at] - market[at]
        for name, at in zip(table["ticker"], first, strict=True)
    ]
    known = [moment.astimezone(NEW_YORK) for moment in table["known"]]
    # A run in the evening before the open can read these.
    early = [
        moment.date() < index[at + 1].date() and moment.time() <= SAME_DAY_UNTIL
        for moment, at in zip(known, first, strict=True)
    ]
    return np.array(jump, dtype=float), np.array(early, dtype=bool)


def _verdict(main: dict, *others: dict) -> str:
    """The common test's verdict. The plans ask of a pass that other numbers are above
    zero too."""
    if main["verdict"] == "too few events":
        return "inconclusive"
    if main["verdict"] == "pass" and not all(
        (judged["main_bp"] or 0) > 0 for judged in others
    ):
        return "inconclusive"
    return main["verdict"]


def _fingerprint(root: Path, answers: list) -> str:
    digest = hashlib.sha256()
    for path in (
        root / "filings.jsonl",
        root / "companies.jsonl",
        root / "through.txt",
        *sorted((root / "prices").glob("*.csv")),
    ):
        digest.update(path.name.encode() + path.read_bytes())
    digest.update(json.dumps(answers).encode())
    return digest.hexdigest()


def _first_open(
    table: pd.DataFrame,
    checklist: list,
    frames: dict[str, pd.DataFrame],
    index: pd.DatetimeIndex,
    data: dict[str, np.ndarray],
    judge: Callable[..., dict],
    main: dict,
) -> dict:
    """The study of docs/studies/unseen-first-open.md, on the same answers."""
    jump, early = _openings(table, frames, index)
    signals = _signals(table, checklist, at="first")
    scored = np.array([v is not None for v in checklist], dtype=bool)
    in_time = [v if e else None for v, e in zip(checklist, early, strict=True)]
    plain = judge(signals, data)
    beyond = judge(_beyond(signals, jump[scored], data, index))
    in_the_evening = judge(_signals(table, in_time, at="first"))
    verdict = _verdict(main, plain, beyond, in_the_evening)
    return {
        "verdict": verdict,
        "decision": FIRST_OPEN[verdict],
        "main": main,
        "plain": plain,
        "beyond_jump": beyond,
        "early": in_the_evening,
    }


def measure(root: Path, *, season: int, errand: Errand, spec: ModelSpec) -> dict:
    """Judge the season once. A second call returns the saved result.

    Every release must have an answer or a final refusal. Held and worn out requests
    are neither, because a person can still have them sent.
    """
    first, last = _season(season, spec)
    table, dropped = lines(root, season)
    prompts, unasked = _prompts(root, table, spec)
    found, unanswered = _readings(prompts, errand, spec)
    if pending := unanswered["no answer yet"]:
        raise ValueError(f"Not measured: {pending} releases have no answer yet.")

    keys = [errand.calls.key(spec, SYSTEM, framed) for _, framed in prompts.values()]
    inputs = _fingerprint(
        root,
        [(a, errand.calls.saved(k)) for a, k in zip(prompts, keys, strict=True)],
    )
    result = root / "result.json"
    if result.is_file():
        report = json.loads(result.read_text())
        if report["inputs"] != inputs:
            raise ValueError("The inputs changed after the season was measured.")
        return report

    reading = [found.get(a) for a in table["accession"]]
    checklist = [r.checklist if r else None for r in reading]
    scored = sum(v is not None for v in checklist)
    if not len(table) or scored < ANSWERED * len(table):
        raise ValueError(f"Only {scored} of {len(table)} releases have a score.")

    frames = _frames(root)
    index = pd.DatetimeIndex(_sessions(root))
    data = crowd.panels(frames, index)
    sectors = {
        c["ticker"]: sector(c.get("sic")) for c in read_rows(root / "companies.jsonl")
    }
    similar = bench.neutral(data, frames, index, sectors)

    def judge(signals, numbers=similar, plan=PLAN, draws=DRAWS):
        return bench.judge(signals, numbers, index, plan, draws=draws)

    ai = _signals(table, checklist)
    main = judge(ai)
    plain = judge(ai, data)
    surprise = table["surprise"].to_numpy(dtype=float)
    measurable = np.isfinite(surprise)
    reacted = [v if m else None for v, m in zip(checklist, measurable, strict=True)]
    with_reaction = _signals(table, reacted)
    beyond = judge(
        _beyond(
            with_reaction,
            surprise[[v is not None for v in reacted]],
            data,
            index,
        )
    )

    together = [
        next(a["value"] for a in _answers(line, r, None, VERSION) if a["arm"] == BOTH)
        if np.isfinite(line["surprise"])
        else None
        for line, r in zip(table.to_dict("records"), reading, strict=True)
    ]
    secondary = {
        "direct_answer": judge(
            _signals(table, [r.direct if r else None for r in reading])
        ),
        "reaction": judge(_signals(table, list(surprise))),
        "reaction_and_ai": judge(_signals(table, together)),
        "five_sessions": judge(
            ai, plan=bench.Plan("ranking", horizon=5, cell="Y", block="W", stretch=1)
        ),
        "first_open": judge(_signals(table, checklist, at="first")),
        "favorites_bp": main["favorites_bp"],
    }
    first_open = None
    # The first season gave the idea, so it cannot test it.
    if season == 2:
        first_open = _first_open(
            table, checklist, frames, index, data, judge, secondary["first_open"]
        )
    questions = {}
    for name in QUESTIONS:
        values = [
            r.answers[name].score if r and name not in r.unsupported else None
            for r in reading
        ]
        signals = _signals(table, values)
        order = judge(signals, draws=1)["order"] if len(signals) else None
        questions[name] = {"answers": len(signals), "order": order}

    reasons = unasked + unanswered
    if missing := sum(r is not None and r.checklist is None for r in reading):
        reasons["too few supported answers"] = missing
    # Failed attempts were paid too.
    spent = sum(r["usd"] for r in errand.calls.rows if r["key"] in set(keys))
    collected = _finished(root, season, "collected.json", "unseen-collect")
    priced = _finished(root, season, "priced.json", "unseen-prices")
    report = {
        "season": season,
        "from": str(first),
        "to": str(last),
        "prices_through": str(index[-1].date()),
        "inputs": inputs,
        "reader": {
            "version": VERSION,
            "series": series(spec),
            "model": json.loads(spec.identity()),
        },
        "limited_to": collected["only"],
        "releases": {
            "companies": collected["companies"],
            "filings": collected["filings"],
            "tickers_without_prices": len(priced["missing"]),
            "judged": len(table),
            "asked": len(prompts),
            "answered": len(found),
            "scored": scored,
        },
        "dropped_by_rule": dict(dropped),
        "dropped_by_reader": dict(reasons),
        "unsupported_quotes": sum(len(r.unsupported) for r in found.values()),
        "cut_for_length": sum(r.cut for r in found.values()),
        "spent_usd": round(spent, 4),
        "tries": bench.ATTEMPTS,
        "lucky_chance": round(bench.lucky_chance(bench.ATTEMPTS), 4),
        # A pass shows in plain returns, and is more than an echo of the reaction.
        "verdict": _verdict(main, plain, beyond),
        "main": main,
        "plain": plain,
        "beyond_reaction": beyond,
        "secondary": secondary,
        "first_open_study": first_open,
        "questions_note": "Ideas for a later version only. One of twelve will look "
        "good by luck.",
        "questions": questions,
    }
    _write(result, (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return report


# The table "What each result means" of docs/studies/unseen-first-open.md.
FIRST_OPEN = {
    "pass": "The first result of the AI arm that was announced before it was measured. "
    "A run in the evening then reads the releases of that day before the next open and "
    "locks its answers on paper. That record has to agree before a paper portfolio "
    "uses it.",
    "inconclusive": "Nothing is built on it. A third season with the same rule can "
    "follow in April 2027, as its own attempt, if the owner agrees to its cost of "
    "about $3.",
    "fail": "The advantage of the first season was luck. The idea is dropped.",
}
DROPPED = (
    "The reader in this form is dropped as a way to pick stocks. The nightly reading "
    "stops."
)
CONFIRMED = (
    "The first signal that survives a repeat. It enters a paper portfolio as its own "
    "version, next to one without it."
)
UNCONFIRMED = (
    "Not confirmed. Nothing is built on it. The nightly record goes on and decides."
)
DESCRIPTION = (
    "Both seasons together are reported as a description. The nightly record goes on."
)


def both(first: dict, second: dict) -> str:
    """The sentence of the plan's decision table for two finished seasons."""
    if (first["season"], second["season"]) != (1, 2):
        raise ValueError("Give season 1, then season 2.")
    if first["reader"]["series"] != second["reader"]["series"]:
        raise ValueError("The seasons were read by different readers.")
    if first["verdict"] == "fail":
        return DROPPED
    passed = [s["verdict"] == "pass" for s in (first, second)]
    if all(passed):
        return CONFIRMED
    if any(passed) or second["verdict"] == "fail":
        return UNCONFIRMED
    return DESCRIPTION
