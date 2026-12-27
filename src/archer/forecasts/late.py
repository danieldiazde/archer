"""Write down each new notice of a late report, and see what the stock does afterwards.

The event is that of docs/studies/late-filings.md, and the comparison with similar
stocks is that of docs/studies/late-filings-fair.md. A log kept from now on also keeps
the companies that fail later. Nothing here places an order.
"""

import json
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..companies.score import sector
from ..companies.table import is_fund
from ..data.daily import completed_sessions, download, fill_last_close
from ..events.bench import neutral
from ..events.crowd import edges, groups, panels
from ..events.earnings import MARKET, PRICES, usable
from ..events.edgar import NEW_YORK, Edgar, index_rows
from ..events.files import append_row, read_rows
from ..events.late import FORMS, QUIET
from ..events.offers import quarters
from ..events.study import summarize
from ..sessions import advance, market_hours
from ..version import code_sha256
from .log import Forecast, ForecastLog, Outcome, Question, Recorded
from .stocks import GIVE_UP, PATIENCE, _held, last_session

ARM, VERSION = "late_notice", "1"
HORIZON = 63
# The loss of the first study, 4.7%, minus the 1.5% that its unfair comparison can
# explain at most, rounded.
EXPECTED = -0.03
# A notice older than this many sessions is no longer news.
FRESH = 5
# Filed on every business day, so it shows how far the SEC's list goes.
EVERY_DAY = "8-K"
FIRST_LOOK = timedelta(days=400)
# Filings can enter the index late.
AGAIN = timedelta(days=10)
LOOKBACK = timedelta(days=400)
# More companies than this without prices means that the download failed.
MOST_MISSING = 0.10
NOTICES, LEFT, WAITING, NOTES = (
    "notices.jsonl",
    "left.jsonl",
    "waiting.json",
    "notes.json",
)
# The day of the first run, today's ticker of each open case, and the session of the
# first run that found no price at a case's end.
START, TICKERS, MISSING = "start.json", "tickers.json", "missing.json"
# A download can leave one of the last days blank and fill it in later.
RECENT = 5
# Under another ticker, a noted price must come back this closely, as a share of it.
SAME = 0.005
NO_ANSWER, NO_MARKET = "the SEC did not answer", "no market prices"
NO_PRICES, NO_RECENT = "no prices", "recent prices are incomplete"
TOO_LATE, TAKEN = "seen too late", "another company has this ticker"
# This many new stocks without prices, and most of them, mean a failed download.
FEW = 3

Clock = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


def _replace(path: Path, text: str) -> None:
    """A run that dies while writing must not leave a half file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.part")
    part.write_text(text, encoding="utf8")
    part.replace(path)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else {}


def _key(row: dict) -> str:
    # Companies that file together share one accession number.
    return f"{row['accession']} {row['cik']}"


def _scan(
    root: Path, edgar: Edgar, known: list[dict], today: date
) -> tuple[list[dict], str | None]:
    """Save the new notices. Return all notices and the newest day of the SEC's list."""
    newest = max((r["filed"] for r in known), default=None)
    since = date.fromisoformat(newest) - AGAIN if newest else today - FIRST_LOOK
    wanted = quarters(since, today)
    rows: list[dict] = []
    for number, (year, quarter) in enumerate(wanted):
        try:
            rows += index_rows(edgar, year, quarter, (*FORMS, EVERY_DAY))
        except requests.HTTPError as exc:
            # The SEC opens the index of a quarter only after its first business day.
            code = None if exc.response is None else exc.response.status_code
            if not 0 < number == len(wanted) - 1 or code not in (403, 404):
                raise
    rows = [r for r in rows if str(since) <= r["filed"] <= str(today)]
    through = max((r["filed"] for r in rows), default=None)
    have = {_key(r) for r in known}
    new = [
        {k: r[k] for k in ("accession", "cik", "form", "filed")}
        for r in rows
        if r["form"] in FORMS and _key(r) not in have
    ]
    new = list({_key(r): r for r in new}.values())
    if new:
        known = known + sorted(new, key=lambda r: (r["filed"], r["accession"]))
        _replace(root / NOTICES, "".join(json.dumps(r) + "\n" for r in known))
    return known, through


def first_notices(rows: list[dict]) -> list[dict]:
    """Notices with none by the same company in the 365 days before, as in the study."""
    last: dict[int, date] = {}
    found = []
    for row in sorted(rows, key=lambda r: (r["filed"], r["accession"])):
        filed = date.fromisoformat(row["filed"])
        before = last.get(row["cik"])
        last[row["cik"]] = filed
        if not before or filed - before > QUIET:
            found.append(row)
    return found


def _waited(row: dict, sessions: tuple[date, ...]) -> int:
    """Sessions from the last one on or before the filing date to the newest one. It is
    negative if a later session on or before that date has not finished."""
    filed = date.fromisoformat(row["filed"])
    if filed >= advance(sessions[-1], 1):
        return -1
    return len(sessions) - bisect_right(sessions, filed)


def _facts(forecast: Forecast) -> dict[str, str]:
    """The named entries of the evidence, after the accession number."""
    return dict(x.split(":", 1) for x in forecast.evidence[1:])


def _open(log: ForecastLog) -> tuple[list[Forecast], dict[Question, Forecast]]:
    """Every logged case, and those without an outcome."""
    forecasts, outcomes = log.read()
    done = {o.body.question for o in outcomes}
    logged = [f.body for f in forecasts if f.body.arm == ARM and f.body.status == "ok"]
    return logged, {f.question: f for f in logged if f.question not in done}


def _decided(
    logged: list[Forecast], left: list[dict]
) -> tuple[set[str], dict[int, list]]:
    """The notices that were logged or left out, and each company's filing dates."""
    done = [dict(r) for r in left]
    for f in logged:
        found = _facts(f)
        done.append(
            {"accession": f.evidence[0], "cik": int(found["cik"])}
            | {"filed": found["filed"]}
        )
    filed: dict[int, list] = {}
    for r in done:
        filed.setdefault(r["cik"], []).append(date.fromisoformat(r["filed"]))
    return {_key(r) for r in done}, filed


def _due(
    known: list[dict],
    done: set[str],
    filed: dict[int, list],
    sessions: tuple[date, ...],
    waiting: dict,
    began: str,
) -> tuple[list[dict], list[tuple]]:
    """The first notices to decide tonight, and those that it is too late for."""
    fresh, out = [], []
    for row in first_notices(known):
        day = date.fromisoformat(row["filed"])
        # A notice that shows up late must not log its company a second time.
        if _key(row) in done or any(
            abs(day - other) <= QUIET for other in filed.get(row["cik"], [])
        ):
            continue
        waited = _waited(row, sessions)
        if 0 <= waited <= FRESH:
            fresh.append(row)
        # Older notices from before the log began were never its business.
        elif waited > FRESH and (_key(row) in waiting or row["filed"] >= began):
            label, reason = waiting.get(_key(row), [str(row["cik"]), TOO_LATE])
            out.append((row, label, reason))
    return fresh, out


def _tickers(cases: list[Forecast], listing: list[dict]) -> dict[str, str | None]:
    """Each open case's ticker today. The company number is the fixed name. None means
    that the old ticker now belongs to another company."""
    today = {c["cik_str"]: c["ticker"] for c in listing}
    taken = set(today.values())
    found = {}
    for f in cases:
        name = f.question.asset
        kept = None if name in taken else name
        found[f"{f.question.as_of} {name}"] = today.get(int(_facts(f)["cik"]), kept)
    return found


def _traded(
    found: list[tuple[dict, str, str]], sessions: tuple[date, ...]
) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """Split companies into cases, those left out for good and those to try again."""
    index = pd.DatetimeIndex(sessions)
    frames = download([MARKET, *sorted(t for _, t, _ in found)], sessions)
    frames = {t: f for t, f in frames.items() if f["Close"].notna().any()}
    fill_last_close(frames, sessions)
    market = frames.get(MARKET)
    if market is None or not usable(market.reindex(index)).all():
        return [], [], [(row, t, NO_MARKET) for row, t, _ in found]
    cases, out, wait, ready = [], [], [], []
    for row, ticker, sic in found:
        if ticker not in frames:
            wait.append((row, ticker, NO_PRICES))
            continue
        recent = frames[ticker].reindex(index).iloc[-RECENT:]
        if np.isfinite(recent[[*PRICES, "Volume"]].astype(float)).all(axis=None):
            ready.append((row, ticker, sic))
        else:
            wait.append((row, ticker, NO_RECENT))
    if ready:
        data = panels({MARKET: market} | {t: frames[t] for _, t, _ in ready}, index)
        group = groups(data["dollars"])[-1]
        names = list(data["names"])
        for row, ticker, sic in ready:
            column = names.index(ticker)
            if group[column] < 0:
                out.append((row, ticker, "trades too little or short history"))
            else:
                dollars = float(data["dollars"][-1, column])
                cases.append((row, ticker, sic, dollars, frames[ticker]))
    return cases, out, wait


def _decide(
    edgar: Edgar,
    listing: list[dict] | None,
    rows: list[dict],
    taken: set[str],
    sessions: tuple[date, ...],
) -> tuple[list[tuple], list[tuple], list[tuple], int]:
    """Ask the SEC who filed, and the prices whether the stock trades enough. Also
    return how many stocks needed prices."""
    if listing is None:
        return [], [], [(r, str(r["cik"]), NO_ANSWER) for r in rows], 0
    tickers = {c["cik_str"]: c["ticker"] for c in listing}
    owners: dict[str, int] = {}
    for company in listing:
        owners.setdefault(company["ticker"], company["cik_str"])
    found, out, wait = [], [], []
    for row in rows:
        ticker = tickers.get(row["cik"])
        if ticker is None:
            out.append((row, str(row["cik"]), "no ticker"))
            continue
        if owners[ticker] != row["cik"] or ticker in taken:
            out.append((row, str(row["cik"]), TAKEN))
            continue
        try:
            about = edgar.about(row["cik"])
        except requests.RequestException:
            wait.append((row, ticker, NO_ANSWER))
            continue
        sic = str(about.get("sic") or "")
        if is_fund(about["name"], sic):
            out.append((row, ticker, "fund"))
        else:
            found.append((row, ticker, sic))
    if not found:
        return [], out, wait, 0
    cases, thin, later = _traded(found, sessions)
    return cases, out + thin, wait + later, len(found)


def _problems(wait: list[tuple], asked: int) -> list[str]:
    """One stock without prices is ordinary. Many, or no market, are a failure."""
    found = [f"{label}: {reason}" for _, label, reason in wait if reason == NO_ANSWER]
    if any(reason == NO_MARKET for _, _, reason in wait):
        found.append("No market prices.")
    none = sum(reason in (NO_PRICES, NO_RECENT) for _, _, reason in wait)
    if none >= FEW and 2 * none > asked:
        found.append(f"{none} of {asked} new stocks have no prices")
    return found


def record(root: Path, *, edgar: Edgar, clock: Clock = _now) -> dict:
    """Lock the new cases before the next open. Safe to repeat."""
    root.mkdir(parents=True, exist_ok=True)
    now = clock()
    session = last_session(now)
    deadline = market_hours(advance(session, 1))[0]
    today = now.astimezone(NEW_YORK).date()
    problems: list[str] = []
    report: dict = {
        "session": str(session),
        "next_open": deadline.isoformat(),
        "index_through": None,
        "notices": 0,
        "recorded": [],
        "left": {},
        "waiting": [],
        "problems": problems,
        "missed_deadline": now >= deadline,
    }
    began = _load(root / START).get("began")
    if began is None:
        began = str(session)
        _replace(root / START, json.dumps({"began": began}) + "\n")
    known = read_rows(root / NOTICES)
    try:
        known, through = _scan(root, edgar, known, today)
    except requests.RequestException as exc:
        problems.append(f"The SEC's list could not be read: {type(exc).__name__}")
    else:
        report["index_through"] = through
        if through is None or through < str(session):
            problems.append(f"The SEC's list ends on {through}")
    report["notices"] = len(known)

    log = ForecastLog(root / "forecasts.sqlite", clock=clock)
    logged, still_open = _open(log)
    sessions = completed_sessions(session - LOOKBACK, now)
    fresh, out = [], []
    if not report["missed_deadline"]:
        done, filed = _decided(logged, read_rows(root / LEFT))
        waiting = _load(root / WAITING)
        fresh, out = _due(known, done, filed, sessions, waiting, began)
    listing = None
    if fresh or still_open:
        try:
            listing = edgar.companies()
        except requests.RequestException as exc:
            if still_open:
                name = type(exc).__name__
                problems.append(f"The SEC's ticker list could not be read: {name}")
    open_cases = list(still_open.values())
    if report["missed_deadline"]:
        if listing is not None:
            text = json.dumps(_tickers(open_cases, listing), sort_keys=True)
            _replace(root / TICKERS, text + "\n")
        return report

    taken = {f.question.asset for f in logged if f.question.as_of == session}
    cases, refused, wait, asked = (
        _decide(edgar, listing, fresh, taken, sessions) if fresh else ([], [], [], 0)
    )
    out += refused

    code, forecasts = code_sha256() if cases else "", []
    for row, ticker, sic, dollars, frame in cases:
        _replace(root / "history" / f"{session}-{ticker}.csv", frame.to_csv())
        forecasts.append(
            Forecast(
                question=Question(
                    asset=ticker, target="similar", horizon=HORIZON, as_of=session
                ),
                arm=ARM,
                version=VERSION,
                status="ok",
                value=EXPECTED,
                features={
                    "dollars": dollars,
                    "waited": float(_waited(row, sessions)),
                },
                evidence=(
                    row["accession"],
                    f"form:{row['form']}",
                    f"filed:{row['filed']}",
                    f"cik:{row['cik']}",
                    f"sic:{sic}",
                ),
                code_sha256=code,
            )
        )
    if forecasts and clock() >= deadline:
        report["missed_deadline"] = True
    elif forecasts:
        log.add_forecasts(forecasts)
        report["recorded"] = [f.question.asset for f in forecasts]
        open_cases += forecasts
    if listing is not None:
        text = json.dumps(_tickers(open_cases, listing), sort_keys=True)
        _replace(root / TICKERS, text + "\n")

    for row, label, reason in out:
        line = {k: row[k] for k in ("accession", "cik", "filed")}
        ticker = None if label == str(row["cik"]) else label
        append_row(root / LEFT, line | {"ticker": ticker, "reason": reason})
        report["left"][label] = reason
    still = {_key(row): [label, reason] for row, label, reason in wait}
    _replace(root / WAITING, json.dumps(still, sort_keys=True) + "\n")
    report["waiting"] = [label for _, label, _ in wait]
    problems += _problems(wait, asked)
    return report


def _table_day(days: list[date], case: date) -> date:
    """The newest table from on or before the case. A later one would know which
    companies are still there, so it serves only if there is no other."""
    return max((d for d in days if d <= case), default=min(days))


def _compare(
    root: Path, table: Path, due: list[tuple[Forecast, float]], now: datetime
) -> tuple[dict[Question, float], list[str]]:
    """What each case earned beyond similar stocks. `due` holds each case with its own
    return minus the market's."""
    # A ticker such as NA is not a missing value.
    companies = pd.read_csv(table, dtype=str, keep_default_na=False)
    sectors = {
        t: sector(s) for t, s in zip(companies["ticker"], companies["sic"], strict=True)
    }
    names = sorted(sectors.keys() - {MARKET})
    first = min(f.question.as_of for f, _ in due)
    last = max(f.question.last_session for f, _ in due)
    sessions = tuple(d for d in completed_sessions(first - LOOKBACK, now) if d <= last)
    index = pd.DatetimeIndex(sessions)
    frames = download([MARKET, *names], sessions)
    frames = {t: f for t, f in frames.items() if f["Close"].notna().any()}
    missing = sum(t not in frames for t in names)
    if missing > MOST_MISSING * len(names):
        return {}, [
            f"{missing} of {len(names)} companies in {table.name} have no prices"
        ]
    if MARKET not in frames or not usable(frames[MARKET].reindex(index)).all():
        return {}, ["The market prices for the comparison are incomplete."]
    data = panels(frames, index)
    found: dict[Question, float] = {}
    problems = []
    for day in sorted({f.question.as_of for f, _ in due}):
        cases = [(f, own) for f, own in due if f.question.as_of == day]
        at = index.get_loc(pd.Timestamp(day))
        history = {
            f.question.asset: pd.read_csv(
                root / "history" / f"{day}-{f.question.asset}.csv",
                index_col=0,
                parse_dates=True,
            )
            for f, _ in cases
        }
        part = panels({MARKET: frames[MARKET]} | history, index)
        every = sorted(set(data["names"]) | set(history))
        column = {name: i for i, name in enumerate(every)}
        dollars = np.full((len(index), len(every)), np.nan)
        returns = dollars.copy()
        places = [column[name] for name in data["names"]]
        dollars[:, places] = data["dollars"]
        returns[at, places] = data[f"return_{HORIZON}"][at]
        for i, name in enumerate(part["names"]):
            dollars[:, column[name]] = part["dollars"][:, i]
        industries = dict(sectors)
        for f, own in cases:
            returns[at, column[f.question.asset]] = own
            industries[f.question.asset] = sector(_facts(f)["sic"])
        adjusted = neutral(
            {
                "names": np.array(every),
                "dollars": dollars,
                f"return_{HORIZON}": returns,
            },
            frames | history,
            index,
            industries,
        )
        group = groups(dollars)
        for f, _ in cases:
            name = f.question.asset
            row = pd.DataFrame(
                {
                    "column": [column[name]],
                    "at": [at],
                    "session": [pd.Timestamp(day)],
                    "tier": [group[at, column[name]]],
                }
            )
            value = edges(adjusted, row, HORIZON, Counter())
            if value.empty:
                problems.append(f"{name}: too few similar stocks to compare with")
            else:
                found[f.question] = float(value.iloc[0])
    return found, problems


def _same(held: pd.Series, note: list) -> bool:
    """Whether these prices still give the noted return, so that it is the same share."""
    day = pd.Timestamp(note[0])
    return day in held.index and abs(held[day] - note[1]) <= SAME * (1 + note[1])


def follow(root: Path, *, tables: dict[date, Path], clock: Clock = _now) -> dict:
    """Note how open cases are doing and settle those whose three months are over."""
    now = clock()
    session = last_session(now)
    log = ForecastLog(root / "forecasts.sqlite", clock=clock)
    cases = _open(log)[1]
    done: set[Question] = set()
    problems: list[str] = []
    report: dict = {
        "session": str(session),
        "open": len(cases),
        "settled": {},
        "from_last_note": [],
        "unsettled": [],
        "lost": [],
        "so_far": {},
        "problems": problems,
    }
    if not cases:
        return report
    sessions = completed_sessions(min(q.as_of for q in cases), now)
    index = pd.DatetimeIndex(sessions)
    renamed = _load(root / TICKERS)
    tickers = {q: renamed.get(f"{q.as_of} {q.asset}", q.asset) for q in cases}
    # The SEC's list can name another security of the company, or a new company number
    # for the same share. So the old ticker is asked for too.
    wanted = {q.asset for q in cases} | {t for t in tickers.values() if t}
    frames = download([MARKET, *sorted(wanted)], sessions)
    frames = {t: f for t, f in frames.items() if f["Close"].notna().any()}
    if MARKET not in frames:
        problems.append("No market prices.")
        return report
    notes = _load(root / NOTES)
    before, missing = _load(root / MISSING), {}
    markets: dict[Question, pd.Series] = {}
    due: dict[date, list[tuple[Forecast, float]]] = {}
    for q in sorted(cases, key=lambda q: (q.as_of, q.asset)):
        at, end = sessions.index(q.as_of), pd.Timestamp(q.last_session)
        markets[q] = market = _held(frames[MARKET], index, at)
        own = pd.Series(dtype=float, index=index[:0])
        key, ticker = f"{q.as_of} {q.asset}", tickers[q]
        note = notes.get(key)
        for name in dict.fromkeys((q.asset, ticker)):
            if name in frames and not len(own):
                held = _held(frames[name], index, at)[:end]
                if ticker == q.asset or not note or _same(held, note):
                    own = held
        if len(own):
            day = str(own.index[-1].date())
            if not note or day > note[0]:
                notes[key] = [day, float(own.iloc[-1])]
        # Most closes of the newest session can still be blank, so settle a day later.
        if len(sessions) < 2 or q.last_session > sessions[-2]:
            continue
        priced = len(own) and own.index[-1] == end
        if not priced:
            missing[key] = before.get(key, str(session))
        # A stock that has prices and only lacks its first one may not be gone.
        absent = len(own) or ticker not in frames
        waits = PATIENCE if absent else GIVE_UP
        if priced:
            value = float(own.iloc[-1])
        # One empty answer is not enough. An earlier night must have found none too.
        elif (
            key in notes
            and missing[key] < str(session)
            and advance(q.last_session, waits) <= session
        ):
            value = notes[key][1]
            report["from_last_note"].append(q.asset)
        else:
            if key not in notes and advance(q.last_session, GIVE_UP) <= session:
                report["lost"].append(q.asset)
            else:
                report["unsettled"].append(q.asset)
            continue
        if end not in market.index:
            report["unsettled"].append(q.asset)
        elif not tables:
            report["unsettled"].append(q.asset)
            problems.append(f"{q.asset}: no company table to compare with")
        else:
            table = _table_day(list(tables), q.as_of)
            # Money from a stock that left waits in cash until the end.
            due.setdefault(table, []).append((cases[q], value - float(market[end])))
    _replace(root / NOTES, json.dumps(notes, sort_keys=True) + "\n")
    _replace(root / MISSING, json.dumps(missing, sort_keys=True) + "\n")

    for table, found in sorted(due.items()):
        values, wrong = _compare(root, tables[table], found, now)
        problems += wrong
        log.add_outcomes(Outcome(question=q, value=v) for q, v in values.items())
        for f, _ in found:
            if f.question in values:
                report["settled"][f.question.asset] = values[f.question]
                done.add(f.question)
            else:
                report["unsettled"].append(f.question.asset)
    # Only cases that were settled from a note count as such.
    report["from_last_note"] = [
        t for t in report["from_last_note"] if t in report["settled"]
    ]
    report["open"] = len(cases.keys() - done) - len(report["lost"])
    for q, market in markets.items():
        note = notes.get(f"{q.as_of} {q.asset}")
        if q not in done and note and pd.Timestamp(note[0]) in market.index:
            report["so_far"][q.asset] = [
                str(q.as_of),
                *note,
                float(market[pd.Timestamp(note[0])]),
            ]
    return report


def score(
    forecasts: list[Recorded[Forecast]], outcomes: list[Recorded[Outcome]]
) -> dict:
    """What the cases earned beyond similar stocks, and those bought as in the study."""
    known = {o.body.question: o.body.value for o in outcomes}
    settled = [
        f.body
        for f in forecasts
        if f.body.arm == ARM
        and f.body.version == VERSION
        and f.body.status == "ok"
        and f.body.question in known
    ]

    def part(chosen: list[Forecast]) -> dict:
        values = pd.Series(
            [known[f.question] for f in chosen],
            index=pd.DatetimeIndex([f.question.as_of for f in chosen]),
            dtype=float,
        ).sort_index()
        found = summarize(values, "Q")
        if chosen:
            found["mean_bp"] = round(1e4 * float(values.mean()), 1)
        return found

    same_day = [f for f in settled if f.features["waited"] == 0]
    return part(settled) | {"same_day": part(same_day)}
