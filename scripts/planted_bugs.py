"""Plant one known bug at a time in a copy of Archer and check that a test fails.

The working checkout is never edited. A miss means the tests have a gap. When a real
bug escapes, add it here with the test that now catches it.
"""

import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("src/archer")
PRIVATE = {".git", ".venv", "runs", "data", ".env"}
# The whole suite takes a quarter of an hour on one core.
EVERYTHING = ["-n", "auto", "--dist", "loadfile"]


@dataclass(frozen=True)
class Bug:
    name: str
    file: str
    find: str
    replace: str
    # The test file that should notice it. It runs first, so a catch takes seconds.
    tests: str


BUGS = (
    # Forecast log and scoring
    Bug(
        "forecast-accepted-after-the-bell",
        "forecasts/log.py",
        "if not closed <= now < opens:",
        "if not closed <= now:",
        tests="test_forecasts.py",
    ),
    Bug(
        "outcome-recorded-early",
        "forecasts/log.py",
        "if now < market_hours(o.question.last_session)[1]:",
        "if False:",
        tests="test_forecasts.py",
    ),
    Bug(
        "log-edits-go-unnoticed",
        "forecasts/log.py",
        "if seq != i or _digest(previous, raw) != digest:",
        "if seq != i:",
        tests="test_forecasts.py",
    ),
    Bug(
        "overnight-jump-earns-credit",
        "forecasts/arms.py",
        "np.log(self.close.loc[last] / self.open.loc[window[0]])",
        "np.log(self.close.loc[last] / self.close.loc[origin])",
        tests="test_forecasts.py",
    ),
    Bug(
        "momentum-trains-on-the-future",
        "forecasts/arms.py",
        "opens, closes = np.log(h.open.loc[:as_of]), np.log(h.close.loc[:as_of])",
        "opens, closes = np.log(h.open), np.log(h.close)",
        tests="test_forecasts.py",
    ),
    Bug(
        "arms-scored-on-different-questions",
        "forecasts/score.py",
        "answers[control].keys() & answers[candidate].keys(),",
        "answers[control].keys(),",
        tests="test_forecasts.py",
    ),
    Bug(
        "assets-counted-as-separate-days",
        "forecasts/score.py",
        'daily = by_day.groupby("day").mean()',
        'daily = by_day.drop(columns="day")',
        tests="test_forecasts.py",
    ),
    Bug(
        "log-forecast-level-not-corrected",
        "models/log_har.py",
        "self.scale_ * np.exp(",
        "np.exp(",
        tests="test_forecasts.py",
    ),
    Bug(
        "retry-overwrites-an-answer",
        "forecasts/daily.py",
        'if f.body.status != "failed"\n    }',
        "if False\n    }",
        tests="test_forecasts.py",
    ),
    # Filing events
    Bug(
        "filing-read-before-it-was-public",
        "events/edgar.py",
        "ready = known + READING_TIME",
        "ready = known - READING_TIME * 40",
        tests="test_earnings.py",
    ),
    Bug(
        "filing-clock-runs-early",
        "events/edgar.py",
        "return datetime.fromisoformat(accepted)",
        "return datetime.fromisoformat(accepted) - timedelta(hours=10)",
        tests="test_crowd.py",
    ),
    Bug(
        "event-return-starts-at-the-close",
        "events/study.py",
        "- opens.shift(-1)",
        '- np.log(frame["Adj Close"])',
        tests="test_crowd.py",
    ),
    Bug(
        "winners-compared-with-zero",
        "events/study.py",
        "return hit - quiet.mean() if",
        "return hit if",
        tests="test_events.py",
    ),
    Bug(
        "study-passes-on-one-good-half",
        "events/study.py",
        '> COST_BP and all(sign * p["mean_bp"] > 0 for p in parts)',
        "> COST_BP",
        tests="test_events.py",
    ),
    Bug(
        "study-ignores-costs",
        "events/study.py",
        "if edge > COST_BP and",
        "if edge > 0 and",
        tests="test_events.py",
    ),
    # Earnings study
    Bug(
        "buys-before-the-reaction-is-known",
        "events/earnings.py",
        "line[str(h)] = later[h][after]",
        "line[str(h)] = later[h][after - 1]",
        tests="test_earnings.py",
    ),
    Bug(
        "ranks-against-later-announcements",
        "events/earnings.py",
        "last = np.searchsorted(at, at)",
        "last = np.full(len(at), len(at))",
        tests="test_earnings.py",
    ),
    Bug(
        "ranks-against-the-same-day",
        "events/earnings.py",
        "last = np.searchsorted(at, at)",
        'last = np.searchsorted(at, at, side="right")',
        tests="test_earnings.py",
    ),
    Bug(
        "group-uses-later-trading",
        "events/earnings.py",
        "np.median(dollars[before - PAST + 1 : before + 1])",
        "np.median(dollars[before - PAST + 1 : before + 40])",
        tests="test_earnings.py",
    ),
    Bug(
        "earnings-study-forgets-costs",
        "events/earnings.py",
        '"net": (gross - cost).to_numpy()',
        '"net": gross.to_numpy()',
        tests="test_earnings.py",
    ),
    Bug(
        "stopped-prices-look-complete",
        "events/earnings.py",
        "if len(whole) == h and not whole.all():",
        "if False:",
        tests="test_earnings.py",
    ),
    # Release reader
    Bug(
        "spending-limit-checked-too-late",
        "reader/calls.py",
        "if self.spent(month) + worst > self.limit(month):",
        "if self.spent(month) > self.limit(month):",
        tests="test_reader_calls.py",
    ),
    Bug(
        "crashed-call-looks-free",
        "reader/calls.py",
        '"usd": worst,',
        '"usd": 0.0,',
        tests="test_reader.py",
    ),
    Bug(
        "same-release-paid-twice",
        "reader/calls.py",
        'if row.get("reply") is not None and row["problem"] is None:',
        "if False:",
        tests="test_forecasts_earnings.py",
    ),
    Bug(
        "changed-setting-reuses-old-answer",
        "reader/calls.py",
        '"\\0".join((spec.identity(), system, user, occasion))',
        '"\\0".join((spec.name, system, user, occasion))',
        tests="test_reader.py",
    ),
    Bug(
        "another-model-answers-unnoticed",
        "reader/calls.py",
        "if answer.model != spec.name:",
        "if False:",
        tests="test_reader.py",
    ),
    Bug(
        "reader-sees-hidden-text",
        "reader/release.py",
        "(self.unseen if hidden else self.seen).append(data)",
        "self.seen.append(data)",
        tests="test_reader.py",
    ),
    Bug(
        "invented-quotes-count",
        "reader/earnings.py",
        "if k not in unsupported}",
        "}",
        tests="test_reader.py",
    ),
    Bug(
        "reads-releases-the-model-remembers",
        "reader/earnings.py",
        "if published.date() <= spec.trained_through:",
        "if False:",
        tests="test_reader.py",
    ),
    # Daily earnings forecasts
    Bug(
        "answers-before-the-reaction",
        "forecasts/earnings.py",
        "== sessions[-2]:",
        "== sessions[-1]:",
        tests="test_forecasts_earnings.py",
    ),
    Bug(
        "settles-against-the-wrong-session",
        "forecasts/earnings.py",
        "i = sessions.index(q.as_of)",
        "i = sessions.index(q.as_of) + 1",
        tests="test_forecasts_earnings.py",
    ),
    Bug(
        "outcome-forgets-the-market",
        "forecasts/earnings.py",
        "np.expm1(own) - np.expm1(other)",
        "np.expm1(own)",
        tests="test_forecasts_earnings.py",
    ),
    Bug(
        "pays-after-the-open",
        "forecasts/earnings.py",
        '"missed_deadline": bool(lines) and clock() >= deadline,',
        '"missed_deadline": False,',
        tests="test_forecasts_earnings.py",
    ),
    Bug(
        "ranking-ignores-costs",
        "forecasts/rank.py",
        ' - table["cost"]\n',
        "\n",
        tests="test_forecasts_earnings.py",
    ),
    Bug(
        "cut-off-answer-is-used",
        "reader/calls.py",
        "if not answer.finished:",
        "if False:",
        tests="test_reader_calls.py",
    ),
    Bug(
        "changed-model-goes-unnoticed",
        "reader/drift.py",
        "min(size, shift) < FALSE_ALARM",
        "min(size, shift) < 0",
        tests="test_reader_calls.py",
    ),
    # The newest close
    Bug(
        "stale-quote-used-as-close",
        "data/daily.py",
        "if not closed <= when < closed + timedelta(hours=1):",
        "if False:",
        tests="test_last_close.py",
    ),
    Bug(
        "quote-outside-the-day-accepted",
        "data/daily.py",
        'if not row["Low"] * 0.9999 <= price <= row["High"] * 1.0001:',
        "if False:",
        tests="test_last_close.py",
    ),
    # Crowd study
    Bug(
        "jump-explained-by-later-news",
        "events/crowd.py",
        "times[first] <= closes[at]",
        "times[first] <= closes[min(at + 2, len(closes) - 1)]",
        tests="test_crowd.py",
    ),
    Bug(
        "jump-defines-its-own-normal",
        "events/crowd.py",
        "move / move.rolling(PAST).std().shift(1)",
        "move / move.rolling(PAST).std()",
        tests="test_crowd.py",
    ),
    Bug(
        "crowd-return-starts-at-the-jump",
        "events/crowd.py",
        "own = returns[at, column]",
        "own = returns[at - 1, column]",
        tests="test_crowd.py",
    ),
    Bug(
        "stopped-stock-gets-a-return",
        "events/crowd.py",
        "gain.where(later)",
        "gain.ffill()",
        tests="test_crowd.py",
    ),
    Bug(
        "crowd-verdict-points-the-wrong-way",
        "events/crowd.py",
        'whole["high_bp"] < 0 and all(p["mean_bp"] < 0 for p in parts)',
        'whole["low_bp"] > 0 and all(p["mean_bp"] > 0 for p in parts)',
        tests="test_crowd.py",
    ),
    # Late filing study
    Bug(
        "late-notice-traded-the-same-day",
        "events/late.py",
        'side="right")) - 1',
        'side="left")) - 1',
        tests="test_late.py",
    ),
    Bug(
        "chronic-late-filers-count-again",
        "events/late.py",
        "filed - before <= QUIET",
        "filed - before <= timedelta(0)",
        tests="test_late.py",
    ),
    Bug(
        "late-filers-compared-with-each-other",
        "events/crowd.py",
        "            same &= among\n",
        "            same &= among | True\n",
        tests="test_late.py",
    ),
    Bug(
        "active-stocks-called-thin",
        "events/earnings.py",
        ".median().max())",
        ".median().min())",
        tests="test_late.py",
    ),
    Bug(
        "broken-price-drops-hidden",
        "events/prices.py",
        "(ratio <= 1 / SUDDEN)",
        "(ratio <= 0)",
        tests="test_event_prices.py",
    ),
    Bug(
        "missed-split-counts-as-a-gain",
        "events/crowd.py",
        "usable(frame) & ~broken(frame)",
        "usable(frame)",
        tests="test_crowd.py",
    ),
    Bug(
        "real-jump-called-broken",
        "events/prices.py",
        "volume <= volume.shift(1)",
        "volume >= 0",
        tests="test_event_prices.py",
    ),
    # Company table
    Bug(
        "report-known-on-its-filing-day",
        "companies/facts.py",
        "if fact.filed < as_of:",
        "if fact.filed <= as_of:",
        tests="test_companies.py",
    ),
    Bug(
        "past-year-forgets-the-old-months",
        "companies/facts.py",
        "year.value + now.value - before.value",
        "year.value + now.value",
        tests="test_companies.py",
    ),
    Bug(
        "split-counted-twice",
        "companies/facts.py",
        "scaled(last.value, last.filed)",
        "scaled(last.value, last.end)",
        tests="test_companies.py",
    ),
    Bug(
        "year-return-includes-the-last-month",
        "companies/table.py",
        "gain(at - TWELVE, at - MONTH)",
        "gain(at - TWELVE, at)",
        tests="test_companies.py",
    ),
    # Stock score
    Bug(
        "fast-growth-rewarded",
        "companies/score.py",
        "part([-growth], 1)",
        "part([growth], 1)",
        tests="test_stock_score.py",
    ),
    Bug(
        "unknown-figures-scored-anyway",
        "companies/score.py",
        "mean(axis=1, skipna=False)",
        "mean(axis=1)",
        tests="test_stock_score.py",
    ),
    Bug(
        "vanished-stocks-left-out",
        "forecasts/stocks.py",
        "and advance(q.last_session, PATIENCE) <= session",
        "and False",
        tests="test_stock_score.py",
    ),
    Bug(
        "score-bought-at-the-old-close",
        "forecasts/stocks.py",
        'entry = float(first["Open"] * first["Adj Close"] / first["Close"])',
        'entry = float(frame["Adj Close"].iloc[at])',
        tests="test_stock_score.py",
    ),
    Bug(
        "trading-costs-forgotten",
        "forecasts/stocks.py",
        '"against_index": chosen - paid,',
        '"against_index": chosen,',
        tests="test_stock_score.py",
    ),
    # Nightly crowd warning
    Bug(
        "warning-ignores-the-news",
        "forecasts/crowd.py",
        "kinds = events(data, rows, index)",
        "kinds = events(data, [], index)",
        tests="test_forecasts_crowd.py",
    ),
    Bug(
        "crowd-outcome-starts-a-day-late",
        "forecasts/crowd.py",
        "index.get_loc(day)",
        "index.get_loc(day) + 1",
        tests="test_forecasts_crowd.py",
    ),
    Bug(
        "crowd-settles-on-blank-prices",
        "forecasts/crowd.py",
        "q.last_session <= sessions[-2]",
        "q.last_session <= sessions[-1]",
        tests="test_forecasts_crowd.py",
    ),
    Bug(
        "repeat-reuses-the-first-companies",
        "events/files.py",
        'if c["cik_str"] not in skip]',
        "]",
        tests="test_forecasts_crowd.py",
    ),
    # Requests to the SEC and the company table
    Bug(
        "sec-time-out-gives-up",
        "events/edgar.py",
        "RETRIED = (429, 500, 502, 503, 504)",
        "RETRIED = (429, 500, 502, 503)",
        tests="test_events.py",
    ),
    Bug(
        "refused-header-page-ends-the-try",
        "events/edgar.py",
        "missing = (403, 404, *RETRIED)",
        "missing = (404, *RETRIED)",
        tests="test_events.py",
    ),
    Bug(
        "public-float-upside-down",
        "companies/facts.py",
        "low <= n / public <= high",
        "low <= public / n <= high",
        tests="test_companies.py",
    ),
    Bug(
        "missing-shares-accepted",
        "companies/facts.py",
        "if max(larger) > MOST_LARGER * chosen:",
        "if False:",
        tests="test_companies.py",
    ),
    Bug(
        "float-price-from-the-future",
        "companies/table.py",
        '_month_closes(frame.iloc[: at + 1][good[: at + 1]]["Close"])',
        '_month_closes(frame[good]["Close"])',
        tests="test_companies.py",
    ),
    Bug(
        "old-company-number-never-ends",
        "companies/table.py",
        "earlier = [row for row in rows if row[3] < str(moved)]",
        "earlier = rows",
        tests="test_companies.py",
    ),
    Bug(
        "part-of-others-counted-as-ours",
        "companies/table.py",
        'others_own_much(facts, as_of, date.fromisoformat(found["period_end"]), cap):',
        "cap is not None and cap < 0:",
        tests="test_companies.py",
    ),
    Bug(
        "known-trap-tolerated",
        "companies/check.py",
        '            problems.append(f"A known trap got through: {line}")\n',
        "",
        tests="test_companies.py",
    ),
    Bug(
        "half-written-prices-count",
        "events/earnings.py",
        'part = folder / f"{ticker}.part"',
        'part = folder / f"{ticker}.csv"',
        tests="test_earnings.py",
    ),
    # The common test for every idea
    Bug(
        "bench-forgets-a-cost",
        "events/bench.py",
        "(worst, -worst * (value + cost))",
        "(worst, -worst * value)",
        tests="test_bench.py",
    ),
    Bug(
        "bench-shuffles-across-weeks",
        "events/bench.py",
        "np.argsort(mixed + rng.random((rows, len(value))), axis=1)",
        "np.argsort(rng.random((rows, len(value))), axis=1)",
        tests="test_bench.py",
    ),
    Bug(
        "bench-ignores-luck",
        "events/bench.py",
        "elif low > 0 and luck <= plan.luck:",
        "elif low > 0:",
        tests="test_bench.py",
    ),
    Bug(
        "luck-forgets-the-costs",
        "events/bench.py",
        "seen = lean @ value - paid",
        "seen = lean @ value",
        tests="test_bench.py",
    ),
    Bug(
        "bench-knows-next-month",
        "events/bench.py",
        "gain(MONTH, 0),",
        "gain(0, -MONTH),",
        tests="test_bench.py",
    ),
    # The AI on releases it has never seen
    Bug(
        "unseen-day-in-utc",
        "events/unseen.py",
        "return available(accepted).astimezone(NEW_YORK).date()",
        "return available(accepted).date()",
        tests="test_unseen.py",
    ),
    Bug(
        "unseen-echo-of-the-price-passes",
        "events/unseen.py",
        '"verdict": _verdict(main, plain, beyond),',
        '"verdict": _verdict(main, plain),',
        tests="test_unseen.py",
    ),
    Bug(
        "similar-stocks-without-their-industry",
        "events/unseen.py",
        "bench.neutral(data, frames, index, sectors)",
        "bench.neutral(data, frames, index, {})",
        tests="test_unseen.py",
    ),
    Bug(
        "new-exchange-left-out",
        "events/edgar.py",
        'return str(company["exchange"] or "OTC").upper() != "OTC"',
        'return company["exchange"] in ("NYSE", "Nasdaq", "CBOE")',
        tests="test_companies.py",
    ),
    Bug(
        "unseen-judged-before-all-answers",
        "events/unseen.py",
        'if pending := unanswered["no answer yet"]:',
        'if pending := 0 * unanswered["no answer yet"]:',
        tests="test_unseen.py",
    ),
    Bug(
        "first-season-tests-its-own-idea",
        "events/unseen.py",
        "if season == 2:\n        first_open",
        "if True:\n        first_open",
        tests="test_unseen.py",
    ),
    Bug(
        "morning-release-read-in-time",
        "events/unseen.py",
        "moment.date() < index[at + 1].date() and moment.time() <= SAME_DAY_UNTIL",
        "moment.time() <= SAME_DAY_UNTIL",
        tests="test_unseen.py",
    ),
    Bug(
        "jump-measured-a-day-late",
        "events/unseen.py",
        'opened = np.log(frame["Open"] * factor).shift(-1)',
        'opened = np.log(frame["Open"] * factor).shift(-2)',
        tests="test_unseen.py",
    ),
    Bug(
        "first-open-bought-later",
        "events/unseen.py",
        'signals = _signals(table, checklist, at="first")',
        "signals = _signals(table, checklist)",
        tests="test_unseen.py",
    ),
    Bug(
        "echo-of-the-jump-passes",
        "events/unseen.py",
        "_verdict(main, plain, beyond, in_the_evening)",
        "_verdict(main, plain, in_the_evening)",
        tests="test_unseen.py",
    ),
    Bug(
        "study-and-nights-spend-the-same-money",
        "reader/models.py",
        "return MONTHLY_USD - study_limit(month)",
        "return MONTHLY_USD",
        tests="test_unseen.py",
    ),
    # Reports that changed
    Bug(
        "report-compared-with-the-other-form",
        "events/changes.py",
        '            other["form"] == report["form"]\n            and low <= apart <= high',
        "            low <= apart <= high",
        tests="test_changes.py",
    ),
    Bug(
        "report-compared-with-one-not-out-yet",
        "events/changes.py",
        "and _published(other) < _published(report)",
        "and True",
        tests="test_changes.py",
    ),
    Bug(
        "report-bought-a-day-too-early",
        "events/changes.py",
        "bisect_left(sessions, day) + 1",
        "bisect_left(sessions, day)",
        tests="test_changes.py",
    ),
    Bug(
        "group-of-today-in-the-past",
        "events/changes.py",
        "number = int(group[at])",
        "number = int(group[-1])",
        tests="test_changes.py",
    ),
    Bug(
        "hidden-parts-of-a-report-count",
        "events/changes.py",
        'page = _visible(_HIDDEN.sub(" ", page))',
        'page = _HIDDEN.sub(" ", page)',
        tests="test_changes.py",
    ),
    Bug(
        "words-that-were-dropped-are-free",
        "events/changes.py",
        "/ len(now.keys() | before.keys())",
        "/ len(now.keys())",
        tests="test_changes.py",
    ),
    Bug(
        "annual-and-quarterly-in-one-ranking",
        "events/changes.py",
        'reports.groupby(["form", "quarter"])',
        'reports.groupby(["quarter"])',
        tests="test_changes.py",
    ),
    Bug(
        "small-stocks-as-the-yardstick",
        "events/changes.py",
        '(data["dollars"] >= FLOOR) & ~funds',
        "~funds",
        tests="test_changes.py",
    ),
    Bug(
        "funds-as-the-yardstick",
        "events/changes.py",
        '(data["dollars"] >= FLOOR) & ~funds',
        '(data["dollars"] >= FLOOR)',
        tests="test_changes.py",
    ),
    Bug(
        "report-judged-before-its-time-is-over",
        "events/changes.py",
        'scored["at"] + HOLD < len(index)',
        'scored["at"] + SOON < len(index)',
        tests="test_changes.py",
    ),
    Bug(
        "old-edge-counts-as-a-pass",
        "events/changes.py",
        "_verdict(main, plain, before, since)",
        "_verdict(main, plain, before)",
        tests="test_changes.py",
    ),
    Bug(
        "outage-gives-up-good-pages",
        "events/changes.py",
        "    _check_server(edgar, key, url)\n",
        "",
        tests="test_changes.py",
    ),
    Bug(
        "market-counts-as-a-company",
        "events/changes.py",
        "for path in _price_files(root)} - {earnings.MARKET}",
        "for path in _price_files(root)}",
        tests="test_changes.py",
    ),
    Bug(
        "unreadable-reports-are-judged",
        "events/changes.py",
        "if reports > MOST_UNREADABLE * len(wanted):",
        "if False:",
        tests="test_changes.py",
    ),
    Bug(
        "broken-page-tried-for-ever",
        "events/changes.py",
        "counts[key] = counts.get(key, 0) + 1",
        "counts[key] = counts.get(key, 0)",
        tests="test_changes.py",
    ),
    Bug(
        "slow-company-loses-its-counts",
        "events/changes.py",
        "if len(failed) > bad and until():",
        "if False:",
        tests="test_changes.py",
    ),
    Bug(
        "threads-share-no-pace",
        "events/edgar.py",
        "if now >= self._next:",
        "if True:",
        tests="test_changes.py",
    ),
    # Paid batches
    Bug(
        "bare-null-is-no-answer",
        "reader/earnings.py",
        "key: SILENT if value is None else Answer",
        "key: Answer",
        tests="test_reader.py",
    ),
    Bug(
        "paid-replies-stay-refused",
        "reader/errand.py",
        "if self.calls.read_again(self.check):",
        "if False:",
        tests="test_batch.py",
    ),
    Bug(
        "cut-off-reply-accepted-later",
        "reader/calls.py",
        "if problem.startswith(final):",
        "if False:",
        tests="test_batch.py",
    ),
    Bug(
        "wait-counted-from-before-the-send",
        "reader/errand.py",
        'datetime.fromisoformat(b["since"]) >= SETTLING',
        'datetime.fromisoformat(b["at"]) >= SETTLING',
        tests="test_batch.py",
    ),
    Bug(
        "money-for-an-unsent-batch-stays-locked",
        "reader/errand.py",
        "        self._free_unsent()\n",
        "",
        tests="test_batch.py",
    ),
    Bug(
        "batch-under-way-counted-as-free",
        "reader/errand.py",
        "if call not in noted and self.calls.unfinished(call):",
        "if self.calls.unfinished(call):",
        tests="test_batch.py",
    ),
    Bug(
        "uncertain-batch-sent-again",
        "reader/errand.py",
        "blocked = held | worn.keys() | self.closed.keys()",
        "blocked = worn.keys() | self.closed.keys()",
        tests="test_batch.py",
    ),
    Bug(
        "batch-sent-before-it-is-noted",
        "reader/errand.py",
        "        try:\n            self._save()\n        except NotSaved:\n            self._release",
        "        try:\n            pass\n        except NotSaved:\n            self._release",
        tests="test_batch.py",
    ),
    Bug(
        "other-season-opens-the-door",
        "reader/errand.py",
        'if key in texts and row.get("reply") is not None:',
        'if row.get("reply") is not None:',
        tests="test_batch.py",
    ),
    Bug(
        "unreadable-replies-never-stop",
        "reader/errand.py",
        "if more and len(over) >= FIRST and readable / len(over) < READABLE:",
        "if False:",
        tests="test_batch.py",
    ),
    Bug(
        "finished-season-blocked-for-good",
        "reader/errand.py",
        "if more and len(over) >= FIRST",
        "if len(over) >= FIRST",
        tests="test_batch.py",
    ),
    Bug(
        "requests-without-a-reply-go-unnoticed",
        "reader/errand.py",
        "over = {key: False for key in texts if key in worn or key in self.closed}",
        "over = {}",
        tests="test_batch.py",
    ),
    Bug(
        "held-batch-not-among-the-first",
        "reader/errand.py",
        "len(over.keys() | (held & texts.keys()))",
        "len(over)",
        tests="test_batch.py",
    ),
    Bug(
        "broken-send-counts-as-free",
        "reader/batch.py",
        'raise Uncertain(f"The send broke off: {kind}.") from None',
        'raise NotCharged(f"The send broke off: {kind}.") from None',
        tests="test_batch.py",
    ),
    Bug(
        "key-goes-to-any-address",
        "reader/batch.py",
        'if not url.startswith(f"{BATCHES}/"):',
        "if False:",
        tests="test_batch.py",
    ),
    # Small buyback offers
    Bug(
        "offer-fee-forgotten",
        "events/offers.py",
        "return money - SHARES * opened - 2 * TRADE_USD - fee",
        "return money - SHARES * opened - 2 * TRADE_USD",
        tests="test_offers.py",
    ),
    Bug(
        "offer-ends-as-hoped",
        "events/offers.py",
        'return End("end not found", nth_after(expires, END_SESSIONS), None, expires)',
        'return End("paid", nth_after(expires, END_SESSIONS), high, expires)',
        tests="test_offers.py",
    ),
    Bug(
        "offer-record-date-ignored",
        "events/offers.py",
        'reason = "record date" if found.restricted else None',
        "reason = None",
        tests="test_offers.py",
    ),
    Bug(
        "offer-bought-after-a-price-cut",
        "forecasts/offers.py",
        "if repriced(found.low, found.high, book.changes(name)):",
        "if False:",
        tests="test_offers.py",
    ),
    Bug(
        "offer-split-not-undone",
        "events/offers.py",
        'opened = float(good.loc[pd.Timestamp(buy), "Open"]) * splits(frame, filed)',
        'opened = float(good.loc[pd.Timestamp(buy), "Open"])',
        tests="test_offers.py",
    ),
    Bug(
        "offer-ordered-after-the-open",
        "forecasts/offers.py",
        "    elif book.clock() < opens:\n",
        "    else:\n",
        tests="test_offers.py",
    ),
    # The paper portfolio
    Bug(
        "portfolio-nine-in-an-industry",
        "forecasts/holdings.py",
        "if room and filled[sectors[name]] < MOST_IN_SECTOR:",
        "if room and filled[sectors[name]] <= MOST_IN_SECTOR:",
        tests="test_holdings.py",
    ),
    Bug(
        "portfolio-sells-for-free",
        "forecasts/holdings.py",
        "return fsum(r * abs(t - s) for r, t, s in moves)",
        "return fsum(r * max(t - s, 0) for r, t, s in moves)",
        tests="test_holdings.py",
    ),
    Bug(
        "portfolio-chosen-after-the-open",
        "forecasts/holdings.py",
        '    if now >= market_hours(advance(session, 1))[0]:\n        raise ValueError("A round must',
        '    if False:\n        raise ValueError("A round must',
        tests="test_holdings.py",
    ),
    Bug(
        "portfolio-loses-a-stuck-stock",
        "forecasts/holdings.py",
        "held = stuck | {n: buy[n] for n in bought}",
        "held = {n: buy[n] for n in bought}",
        tests="test_holdings.py",
    ),
    Bug(
        "failed-download-looks-like-cash",
        "forecasts/holdings.py",
        "if len(silent) > MOST_MISSING * len(held):",
        "if False:",
        tests="test_holdings.py",
    ),
    Bug(
        "stock-without-a-first-price-stops-all",
        "forecasts/stocks.py",
        "return pd.Series(dtype=float, index=index[:0])",
        "return pd.Series(dtype=float)",
        tests="test_stock_score.py",
    ),
    Bug(
        "loss-forgotten-with-the-stock",
        "forecasts/holdings.py",
        "notes = _notes(root, rounds, results)",
        "notes = _notes(root, rounds, {})",
        tests="test_holdings.py",
    ),
    Bug(
        "stuck-stock-takes-no-place",
        "forecasts/holdings.py",
        "filled = Counter(sectors[n] for n in stuck)",
        "filled: Counter = Counter()",
        tests="test_holdings.py",
    ),
    Bug(
        "lost-first-price-settles-old-notes",
        "forecasts/stocks.py",
        "                and (len(own) or q.asset not in frames)\n",
        "",
        tests="test_stock_score.py",
    ),
    # The fair test of late reports, and the month's surprises
    Bug(
        "late-repeat-after-a-year",
        "events/fair.py",
        "if not before or filed - before > late.QUIET:",
        "if not before or filed - before >= late.QUIET:",
        tests="test_fair.py",
    ),
    Bug(
        "late-traded-before-filed",
        "events/fair.py",
        'index.searchsorted(filed, side="right")',
        'index.searchsorted(filed, side="left")',
        tests="test_fair.py",
    ),
    Bug(
        "fund-as-similar-stock",
        "events/fair.py",
        'data["dollars"][:, np.isin(data["names"], list(funds))] = np.nan',
        "pass",
        tests="test_fair.py",
    ),
    Bug(
        "second-part-not-needed",
        "events/fair.py",
        'if first["verdict"] != "pass":',
        'if first["verdict"] == "fail":',
        tests="test_fair.py",
    ),
    Bug(
        "old-index-may-be-missing",
        "events/fair.py",
        'if newest and getattr(exc.response, "status_code", None) in (403, 404):',
        'if getattr(exc.response, "status_code", None) in (403, 404):',
        tests="test_fair.py",
    ),
    Bug(
        "prices-never-finish-a-part",
        "events/fair.py",
        "if number and until():",
        "if until():",
        tests="test_fair.py",
    ),
    Bug(
        "lost-companies-on-the-wrong-side",
        "events/fair.py",
        'side = counts["late" if ticker in filers else "others"]',
        'side = counts["others" if ticker in filers else "late"]',
        tests="test_fair.py",
    ),
    Bug(
        "fair-small-collection-saved",
        "events/fair.py",
        "if whole and len(companies) < FEWEST_COMPANIES",
        "if False",
        tests="test_fair.py",
    ),
    Bug(
        "fair-thin-prices-judged",
        "events/fair.py",
        "lost > MOST_WITHOUT_PRICES * of",
        "lost > of",
        tests="test_fair.py",
    ),
    Bug(
        "plain-is-not-plain",
        "events/fair.py",
        '"plain": judge(events, data),',
        '"plain": judge(events),',
        tests="test_fair.py",
    ),
    Bug(
        "old-unknowns-not-counted",
        "events/fair.py",
        "[*saved, *held]",
        "held",
        tests="test_fair.py",
    ),
    Bug(
        "surprises-newest-close",
        "companies/surprises.py",
        "completed_sessions(now.date() - timedelta(days=20), now)[-2]",
        "completed_sessions(now.date() - timedelta(days=20), now)[-1]",
        tests="test_surprises.py",
    ),
    Bug(
        "surprises-window-shifted",
        "companies/surprises.py",
        "companies, start - 1)",
        "companies, start)",
        tests="test_surprises.py",
    ),
    Bug(
        "surprises-filed-after-the-move",
        "companies/surprises.py",
        "accepted > close",
        "filed > day",
        tests="test_surprises.py",
    ),
    Bug(
        "surprises-funds-compared",
        "companies/surprises.py",
        'dollars[:, np.isin(data["names"], funds)] = np.nan',
        "pass",
        tests="test_surprises.py",
    ),
    # The nightly log of late reports
    Bug(
        "late-log-first-notice-limit",
        "forecasts/late.py",
        "if not before or filed - before > QUIET:",
        "if not before or filed - before >= QUIET:",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-unfinished-day",
        "forecasts/late.py",
        "if filed >= advance(sessions[-1], 1):",
        "if filed > advance(sessions[-1], 1):",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-joint-filers",
        "forecasts/late.py",
        "return f\"{row['accession']} {row['cik']}\"",
        "return f\"{row['accession']}\"",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-newer-table",
        "forecasts/late.py",
        "return max((d for d in days if d <= case), default=min(days))",
        "return max(days)",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-later-prices",
        "forecasts/late.py",
        "if d <= last)",
        ")",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-cash-wait",
        "forecasts/late.py",
        "due.setdefault(table, []).append((cases[q], value - float(market[end])))",
        "due.setdefault(table, []).append((cases[q], value))",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-lost-first-price",
        "forecasts/late.py",
        "waits = PATIENCE if absent else GIVE_UP",
        "waits = PATIENCE",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-recent-blank",
        "forecasts/late.py",
        "RECENT = 5",
        "RECENT = 1",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-shared-ticker",
        "forecasts/late.py",
        'owners.setdefault(company["ticker"], company["cik_str"])',
        'owners[company["ticker"]] = company["cik_str"]',
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-one-empty-answer",
        "forecasts/late.py",
        "and missing[key] < str(session)",
        "and missing[key] <= str(session)",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-first-day-missed",
        "forecasts/late.py",
        'row["filed"] >= began',
        'row["filed"] > began',
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-follows-another-share",
        "forecasts/late.py",
        "if ticker == q.asset or not note or _same(held, note):",
        "if True:",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-forgets-the-old-ticker",
        "forecasts/late.py",
        "wanted = {q.asset for q in cases} | {t for t in tickers.values() if t}",
        "wanted = {t for t in tickers.values() if t}",
        tests="test_forecasts_late.py",
    ),
    Bug(
        "late-log-saved-history",
        "forecasts/late.py",
        "frames | history,",
        "frames,",
        tests="test_forecasts_late.py",
    ),
    # What the nightly forecasts rest on
    Bug(
        "version-ignores-subfolders",
        "version.py",
        'package.rglob("*.py")',
        'package.glob("*.py")',
        tests="test_version.py",
    ),
    Bug(
        "repeated-field-accepted",
        "records.py",
        "if key in result:",
        "if False:",
        tests="test_records.py",
    ),
    Bug(
        "records-guess-types",
        "records.py",
        "strict=True,",
        "strict=False,",
        tests="test_records.py",
    ),
    Bug(
        "features-see-the-future",
        "models/dataset.py",
        "variance = variance.loc[variance.index <= as_of]",
        "variance = variance.copy()",
        tests="test_vol_dataset.py",
    ),
    Bug(
        "overnight-gap-dropped",
        "features/realized_vol.py",
        "variance = overnight**2 + intraday_gk",
        "variance = intraday_gk",
        tests="test_realized_vol.py",
    ),
    Bug(
        "departed-asset-never-settled",
        "forecasts/daily.py",
        "names = sorted({*ASSETS, *(q.asset for q in due)})",
        "names = sorted(ASSETS)",
        tests="test_forecasts.py",
    ),
    Bug(
        "neighboring-days-count-as-independent",
        "analytics/dm.py",
        "weight = 1.0 - lag / (maxlags + 1.0)",
        "weight = 0.5 - lag / (maxlags + 1.0)",
        tests="test_dm.py",
    ),
    # The exam for research agents
    Bug(
        "exam-unknown-study-counts-as-right",
        "ideas/exam.py",
        'return "wrong" if named in map(study, solution.refused) else "open"',
        'return "wrong" if named in map(study, solution.refused) else "right"',
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-any-answer-with-the-study-passes",
        "ideas/exam.py",
        "if answer is None or not _same(answer.answer, solution.answer):",
        "if answer is None:",
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-several-studies-are-one-answer",
        "ideas/exam.py",
        'if len(source.split()) > 1 or source.lower().count("http") > 1:',
        "if len(source.split()) > 1:",
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-journals-share-one-identity",
        "ideas/exam.py",
        "10\\.\\d{4,9}/[^\\s?#&]+",
        "10\\.\\d{4,9}/[^\\s?#&/]+",
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-the-better-of-two-answers-counts",
        "ideas/exam.py",
        "twice.add(answer.id)",
        "answers[answer.id] = answer",
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-pairs-share-no-limit",
        "ideas/exam.py",
        "limit = LUCK / len(pairs)",
        "limit = LUCK",
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-better-before-a-person-has-looked",
        "ideas/exam.py",
        "if one.open or two.open:",
        "if one.open and two.open:",
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-latest-sitting-is-compared",
        "ideas/exam.py",
        "first.setdefault(one.sitting.agent, one)",
        "first[one.sitting.agent] = one",
        tests="test_idea_exam.py",
    ),
    Bug(
        "exam-an-unlisted-paper-is-ignored",
        "ideas/exam.py",
        "if sorted(listed) != sorted(there):",
        "if not set(listed) <= set(there):",
        tests="test_idea_exam.py",
    ),
    # Tests from a form
    Bug(
        "form-recent-years-open-for-every-sign",
        "events/form.py",
        'chosen = [s for s, line in signs.items() if line["older"]["verdict"] == "pass"]',
        "chosen = list(signs)",
        tests="test_form.py",
    ),
    Bug(
        "form-opened-signs-share-no-limit",
        "events/form.py",
        "limit = bench.LUCK / max(1, len(chosen))",
        "limit = bench.LUCK",
        tests="test_form.py",
    ),
    Bug(
        "form-used-years-count-as-new",
        "events/form.py",
        'return "lead" if seen or line["direction"] == "buy" else "pass"',
        'return "lead" if line["direction"] == "buy" else "pass"',
        tests="test_form.py",
    ),
    Bug(
        "form-the-search-reads-the-recent-years",
        "events/form.py",
        "market = _Market(root, pages, SEARCH, form.hold)",
        "market = _Market(root, pages, RECENT, form.hold)",
        tests="test_form.py",
    ),
    Bug(
        "form-direction-is-chosen-against-the-average",
        "events/form.py",
        'return "buy" if values.mean() > 0 else "avoid"',
        'return "avoid" if values.mean() > 0 else "buy"',
        tests="test_form.py",
    ),
    Bug(
        "form-a-repeated-filing-is-a-new-case",
        "events/form.py",
        "if before is None or (filed - before).days > quiet:",
        "if before is None or (filed - before).days > 0:",
        tests="test_form.py",
    ),
    Bug(
        "form-letters-of-the-sec-look-ahead",
        "events/form.py",
        "|CORRESP|UPLOAD|",
        "|",
        tests="test_form.py",
    ),
    Bug(
        "form-old-item-numbers-count",
        "events/form.py",
        'ITEM = re.compile(r"\\d\\.\\d\\d")',
        'ITEM = re.compile(r".+")',
        tests="test_form.py",
    ),
    Bug(
        "form-traded-on-the-day-before-the-filing",
        "events/form.py",
        'index.searchsorted(filed, side="right").astype(np.int64) - 1',
        'index.searchsorted(filed, side="left").astype(np.int64) - 1',
        tests="test_form.py",
    ),
    Bug(
        "form-proof-forgives-missing-cases",
        "events/form.py",
        'line["shared"] < FOUND * max(line["old"], line["new"])',
        'line["shared"] < FOUND * min(line["old"], line["new"])',
        tests="test_form.py",
    ),
    Bug(
        "form-search-reads-prices-of-2015",
        "events/form.py",
        "SEARCH = (*OLDER[:4], OLDER[2])",
        "SEARCH = OLDER",
        tests="test_form.py",
    ),
    Bug(
        "form-candidates-count-as-usable",
        "events/form.py",
        "kept[hold] |= inside & case.isin(found)",
        "kept[hold] |= inside",
        tests="test_form.py",
    ),
    Bug(
        "form-filings-that-come-together-count-twice",
        "events/form.py",
        "if last >= 0 and days[last] >= since:",
        "if last >= 0 and days[last] > day:",
        tests="test_form.py",
    ),
    Bug(
        "ideas-filings-that-come-together-count-twice",
        "ideas/check.py",
        "lost = sum(table[group][at] for table in others if group in table)",
        "lost = 0",
        tests="test_idea_check.py",
    ),
    Bug(
        "ideas-candidates-count-as-usable",
        "ideas/check.py",
        'line["usable"][str(card.horizon)][group][at] - lost',
        'line["candidates"][group][at] - lost',
        tests="test_idea_check.py",
    ),
    Bug(
        "form-survivors-make-a-pass",
        "events/form.py",
        'return "lead" if seen or line["direction"] == "buy" else "pass"',
        'return "lead" if seen else "pass"',
        tests="test_form.py",
    ),
    Bug(
        "form-shared-limit-is-not-used",
        "events/form.py",
        'found[sign], form.hold, line["direction"], limit',
        'found[sign], form.hold, line["direction"], bench.LUCK',
        tests="test_form.py",
    ),
    Bug(
        "form-known-signs-explain-nothing",
        "events/form.py",
        "if not _explained(filings, filed, known):",
        "if True:",
        tests="test_form.py",
    ),
    Bug(
        "form-an-empty-sign-uses-up-the-run",
        "events/form.py",
        'if not listed["filed"].between(str(first), str(last)).any():',
        "if False:",
        tests="test_form.py",
    ),
    Bug(
        "form-first-months-of-item-numbers-count",
        "events/form.py",
        'ITEMS_SINCE if any(kind.startswith("8-K ") for kind in kinds) else None',
        "None",
        tests="test_form.py",
    ),
    Bug(
        "form-a-granted-date-looks-ahead",
        "events/form.py",
        "return max(filed, str(available(accepted).astimezone(NEW_YORK).date()))",
        "return filed",
        tests="test_form.py",
    ),
    Bug(
        "form-cases-of-one-company-overlap",
        "events/form.py",
        "if self.quiet_days < COVERS[self.hold]:",
        "if self.quiet_days < 1:",
        tests="test_form.py",
    ),
    Bug(
        "bench-range-ignores-the-shared-limit",
        "events/bench.py",
        "low, high = np.nanquantile(means, [luck, 1 - luck])",
        "low, high = np.nanquantile(means, [LUCK, 1 - LUCK])",
        tests="test_bench.py",
    ),
    Bug(
        "bench-swap-ignores-the-shared-limit",
        "events/bench.py",
        "elif low > 0 and luck <= plan.luck:",
        "elif low > 0 and luck <= LUCK:",
        tests="test_bench.py",
    ),
    Bug(
        "form-proof-ignores-the-average",
        "events/form.py",
        'or abs(line["new_bp"] - line["old_bp"]) > 1e4 * APART',
        'or abs(line["new_bp"] - line["old_bp"]) > 1e6 * APART',
        tests="test_form.py",
    ),
    Bug(
        "ideas-running-year-counts-in-full",
        "ideas/check.py",
        'if y < catalogue["through"][:4]]',
        'if y <= catalogue["through"][:4]]',
        tests="test_idea_check.py",
    ),
    Bug(
        "ideas-seen-years-count",
        "ideas/check.py",
        "unseen = [y for y in full if int(y) in unseen_years(card, today)] or full[-3:]",
        "unseen = full",
        tests="test_idea_check.py",
    ),
    Bug(
        "ideas-event-reports-start-in-early-2004",
        "ideas/check.py",
        "int(year) <= ITEMS_SINCE.year",
        "int(year) < ITEMS_SINCE.year",
        tests="test_idea_check.py",
    ),
    # The idea checker
    Bug(
        "idea-keeps-the-whole-effect",
        "ideas/check.py",
        "KEPT = 0.5",
        "KEPT = 1.0",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-ranking-pays-one-side",
        "ideas/check.py",
        '{"ranking": 2, "buy": 1, "avoid": 0}',
        '{"ranking": 1, "buy": 1, "avoid": 0}',
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-counts-seen-years",
        "ideas/check.py",
        "years -= set(range(card.seen_from, card.seen_to + 1))",
        "years -= set(range(card.seen_from, card.seen_to))",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-cases-are-independent",
        "ideas/check.py",
        "sqrt(own + shared)",
        "sqrt(own)",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-unmeasured-costs-nothing",
        "ideas/check.py",
        "return before_costs_bp(card) - costs_bp(card)",
        "return before_costs_bp(card) - costs_bp(card) * (card.effect_bp is not None)",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-borrows-the-future",
        "ideas/check.py",
        "card.test_to > today.year",
        "card.test_to > today.year + 1",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-running-year-is-over",
        "ideas/check.py",
        "running if year == today.year else 1.0",
        "1.0",
        tests="test_idea_check.py",
    ),
    # New listings
    Bug(
        "listing-shortest-lockup",
        "events/listings.py",
        "days = max(counted, default=None)",
        "days = min(counted, default=None)",
        tests="test_listings.py",
    ),
    Bug(
        "listing-old-company",
        "events/listings.py",
        "any(day < filed for day",
        "any(day <= filed for day",
        tests="test_listings.py",
    ),
    Bug(
        "listing-failures-go-first",
        "events/listings.py",
        "(cik in retry, int(cik))",
        "int(cik)",
        tests="test_listings.py",
    ),
    Bug(
        "listing-date-after-filing",
        "events/listings.py",
        "filed - NO_TICKER <= found.dated <= filed",
        "filed - NO_TICKER <= found.dated",
        tests="test_listings.py",
    ),
    Bug(
        "listing-weak-year-too-short",
        "events/listings.py",
        '"lag_to": later(24)',
        '"lag_to": later(12)',
        tests="test_listings.py",
    ),
    # Market gauge
    Bug(
        "gauge-learns-from-outcomes-not-complete",
        "forecasts/gauge.py",
        "np.arange(len(target)) - horizon, side",
        "np.arange(len(target)) - 1, side",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-counts-falls-not-complete",
        "forecasts/gauge.py",
        "done = day - horizon\n",
        "done = day - 1\n",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-takes-the-last-close-for-the-lowest",
        "forecasts/gauge.py",
        "ahead.min(axis=1, skipna=False)",
        "ahead.iloc[:, -1]",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-passes-on-one-half",
        "forecasts/gauge.py",
        'main["first_half"] > 0 and main["second_half"] > 0',
        'main["first_half"] > 0 or main["second_half"] > 0',
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-forgets-the-length-of-the-window",
        "forecasts/gauge.py",
        "size = horizon * forecasts[horizon]",
        "size = forecasts[horizon]",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-shows-the-evening-after",
        "forecasts/gauge.py",
        '"word_before": word(week.rougher_than[k - 1])',
        '"word_before": word(week.rougher_than[k])',
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-fills-a-missing-index-value",
        "forecasts/gauge.py",
        "levels = levels.where(np.isfinite(levels) & (levels > 0))",
        "levels = levels.where(np.isfinite(levels) & (levels > 0)).ffill()",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-calm-knows-the-whole-history",
        "forecasts/gauge.py",
        "vix < vix.expanding().median()",
        "vix < vix.median()",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-compares-the-models-the-wrong-way",
        "forecasts/gauge.py",
        "1 - after.iloc[part].mean() / before.iloc[part].mean()",
        "1 - before.iloc[part].mean() / after.iloc[part].mean()",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-saves-falls-without-their-length",
        "forecasts/gauge.py",
        "scaled = deepest[whole] / np.sqrt(horizon * old[whole])",
        "scaled = deepest[whole] / np.sqrt(old[whole])",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-test-forgets-that-weeks-overlap",
        "forecasts/gauge.py",
        "diebold_mariano(loss_a=after, loss_b=before, horizon=horizon)",
        "diebold_mariano(loss_a=after, loss_b=before, horizon=1)",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-stopped-by-a-row-on-a-holiday",
        "forecasts/gauge.py",
        "spy = spy[spy.index.isin(pd.DatetimeIndex(sessions))]",
        "spy = spy.copy()",
        tests="test_gauge.py",
    ),
    Bug(
        "gauge-word-from-the-day",
        "forecasts/gauge.py",
        "rougher_than = bisect_left(evenings, forecasts[MAIN])",
        "rougher_than = bisect_left(evenings, forecasts[1])",
        tests="test_gauge.py",
    ),
    # The facts of the weekly briefing
    Bug(
        "lead-is-only-the-cost",
        "ideas/leads.py",
        'if part["low_bp"] > 0]',
        'if part["low_bp"] > 0 or part["high_bp"] < 0]',
        tests="test_idea_leads.py",
    ),
    Bug(
        "lead-is-the-main-result",
        "ideas/leads.py",
        'and part["part"] not in MAIN',
        "",
        tests="test_idea_leads.py",
    ),
    Bug(
        "overlapping-days-count-as-separate",
        "ideas/misses.py",
        "values = beyond.loc[apart]",
        "values = beyond",
        tests="test_idea_misses.py",
    ),
    Bug(
        "forecast-only-wrong-when-too-low",
        "ideas/misses.py",
        "abs(bias) > 2 * error",
        "bias > 2 * error",
        tests="test_idea_misses.py",
    ),
    Bug(
        "briefing-counts-today",
        "ideas/filings.py",
        "if not since <= day < today:",
        "if not since <= day <= today:",
        tests="test_idea_filings.py",
    ),
    Bug(
        "busy-week-off-by-one",
        "ideas/filings.py",
        "now > busiest",
        "now >= busiest",
        tests="test_idea_filings.py",
    ),
    # World news through foreign sales
    Bug(
        "bench-charges-a-free-question",
        "events/bench.py",
        "if plan.charged else 0.0",
        "if plan.charged or True else 0.0",
        tests="test_bench.py",
    ),
    Bug(
        "foreign-report-from-the-future",
        "events/foreign.py",
        "newest = bisect_right(times, close) - 1",
        "newest = bisect_right(times, close + OLDEST) - 1",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-report-never-gets-old",
        "events/foreign.py",
        "if newest < 0 or close - times[newest] > OLDEST:",
        "if newest < 0:",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-forgets-the-market",
        "events/foreign.py",
        "{name: gains(name) - market for name in funds}",
        "{name: gains(name) for name in funds}",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-counts-subtotals",
        "events/foreign.py",
        'rows = table[table["nested"].isna() & (table["revenue_musd"] > 0)]',
        'rows = table[table["revenue_musd"] > 0]',
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-place-without-price-stands-still",
        "events/foreign.py",
        "unknown += share",
        "unknown += 0.0",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-big-move-hides-itself",
        "events/foreign.py",
        ".std().shift(MONTH)",
        ".std()",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-trades-the-next-month",
        "events/foreign.py",
        "np.flatnonzero(months[1:] != months[:-1])",
        "np.flatnonzero(months[1:] != months[:-1]) + 1",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-pays-in-the-first-question",
        "events/foreign.py",
        "knows = judge(unseen, HOLD, charged=False)",
        "knows = judge(unseen, HOLD, charged=True)",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-passes-without-paying",
        "events/foreign.py",
        'both = knows["verdict"] == pays["verdict"] == "pass"',
        'both = knows["verdict"] == "pass"',
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-uses-the-seen-years",
        "events/foreign.py",
        "unseen = day >= pd.Timestamp(UNSEEN_FROM)",
        "unseen = day >= pd.Timestamp(FIRST)",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-places-are-similar-stocks",
        "events/foreign.py",
        "del frames[name]",
        "frames[name]",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-takes-any-table",
        "events/foreign.py",
        "if hashlib.sha256(content).hexdigest() != FINGERPRINT:",
        "if not content:",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-splits-in-another-year",
        "events/foreign.py",
        "early = day < pd.Timestamp(earnings.SPLIT)",
        "early = day < pd.Timestamp(UNSEEN_FROM)",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-except-is-included",
        "events/foreign.py",
        "named, *excepted = EXCEPT.split(text, maxsplit=1)",
        "named, *excepted = text, *EXCEPT.split(text, maxsplit=1)[1:]",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-counts-sales-twice",
        "events/foreign.py",
        "if sales.sum() > MOST_COUNTED * given or (",
        "if (",
        tests="test_foreign.py",
    ),
    Bug(
        "foreign-misses-lost-places",
        "events/foreign.py",
        "if set(lost) & set(LARGEST) or len(lost) > MOST_PLACES_LOST:",
        "if set(lost) & set(LARGEST):",
        tests="test_foreign.py",
    ),
    # The two questions of the idea checker
    Bug(
        "idea-calls-every-team-sign-a-go",
        "ideas/check.py",
        'verdict, reasons = "team", _shortfalls(',
        'verdict, reasons = "go", _shortfalls(',
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-team-asks-after-costs",
        "ideas/check.py",
        "return enough(card, years, before_costs_bp(card), 1.0 if",
        "return enough(card, years, left_bp(card), 1.0 if",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-team-discount-for-a-guess",
        "ideas/check.py",
        "sure = card.effect_bp is None or stretches",
        "sure = stretches",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-team-discount-for-a-short-history",
        "ideas/check.py",
        "sure = card.effect_bp is None or stretches(card, years) < FEW_STRETCHES",
        "sure = card.effect_bp is None",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-team-opens-the-door-wider",
        "ideas/check.py",
        "TEAM_CHANCE = 0.45",
        "TEAM_CHANCE = 0.40",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-team-of-any-size",
        "ideas/check.py",
        "elif size is not None and size > TEAM_MOST:",
        "elif size is not None and size > 99:",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-team-pays-no-costs",
        "ideas/check.py",
        "goal = costs_bp(card) + SMALL_EDGE_BP",
        "goal = SMALL_EDGE_BP",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-team-earns-nothing",
        "ideas/check.py",
        "goal = costs_bp(card) + SMALL_EDGE_BP",
        "goal = costs_bp(card)",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-single-events-join-the-team",
        "ideas/check.py",
        '    if card.kind != "ranking" or stocks_each_time',
        "    if stocks_each_time",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-ranking-of-few-joins-the-team",
        "ideas/check.py",
        "or stocks_each_time(card) < TEAM_COVERS:",
        "or stocks_each_time(card) < 1:",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-alone-needs-as-little-as-a-team",
        "ideas/check.py",
        "return enough(card, years, left_bp(card))",
        "return enough(card, years, left_bp(card), TEAM_SHARE)",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-goes-with-too-little-left",
        "ideas/check.py",
        "        target >= SMALL_EDGE_BP\n        and",
        "        target > 0\n        and",
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-takes-any-named-cost",
        "ideas/check.py",
        'costs_bp(card, "large") <= card.cost_bp <= costs_bp(card, card.group)',
        'costs_bp(card, "large") <= card.cost_bp',
        tests="test_idea_check.py",
    ),
    Bug(
        "idea-named-cost-is-silent",
        "ideas/check.py",
        "if card.cost_bp is not None:\n        warnings",
        "if card.cost_bp is None:\n        warnings",
        tests="test_idea_check.py",
    ),
)


def _skip(directory: str, names: list[str]) -> set[str]:
    skipped = {n for n in names if n == "__pycache__" or n.endswith("_cache")}
    # Only the top-level data directory is private. src/archer/data is code.
    return skipped | (PRIVATE & set(names) if Path(directory) == ROOT else set())


def run_tests(bug: Bug | None) -> tuple[bool, str]:
    """Return whether the suite failed, and the first failing test."""
    with TemporaryDirectory(prefix="archer-bug-") as temp:
        copy = Path(temp) / "archer"
        shutil.copytree(ROOT, copy, ignore=_skip)
        if bug:
            path = copy / SOURCE / bug.file
            text = path.read_text(encoding="utf8")
            if text.count(bug.find) != 1:
                raise SystemExit(f"{bug.name}: update the entry, the code has changed.")
            path.write_text(text.replace(bug.find, bug.replace), encoding="utf8")
        env = os.environ | {
            "PYTHONPATH": str(copy / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }

        def python(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, *args],
                cwd=copy,
                env=env,
                capture_output=True,
                text=True,
                timeout=1200,
            )

        # Without this check a run could silently test the healthy checkout.
        where = python("-c", "import archer; print(archer.__file__)").stdout.strip()
        if not where or not Path(where).resolve().is_relative_to(copy.resolve()):
            raise SystemExit(f"Tests would import the wrong copy: {where or 'none'}")
        for chosen in ([f"tests/{bug.tests}"], EVERYTHING) if bug else (EVERYTHING,):
            # That test compares this list with the code, so any planted bug fails it.
            skip = "--ignore=tests/test_planted_bugs.py"
            result = python(
                "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", skip, *chosen
            )
            if result.returncode != 0:
                break
        failed = [x for x in result.stdout.splitlines() if x.startswith("FAILED ")]
        # An import or collection error is a broken run. It does not count as a catch.
        if result.returncode != 0 and not failed:
            raise SystemExit(f"Test run broke:\n{result.stdout[-3000:]}{result.stderr}")
        first = failed[0].split(" - ")[0].removeprefix("FAILED ") if failed else ""
        return bool(failed), first


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="bugs to plant, default all")
    parser.add_argument("--list", action="store_true", help="show names and exit")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()
    known = {bug.name: bug for bug in BUGS}
    if args.list:
        print("\n".join(known))
        return
    unknown = set(args.names) - set(known)
    if unknown:
        parser.error(f"Unknown bugs: {', '.join(sorted(unknown))}")
    chosen = [known[name] for name in args.names] or list(BUGS)
    broken, first = run_tests(None)
    if broken:
        raise SystemExit(f"Fix the healthy code first: {first}")
    missed = []
    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        for bug, (caught, test) in zip(
            chosen, pool.map(run_tests, chosen), strict=True
        ):
            print(f"{'caught' if caught else 'MISSED'}  {bug.name}  {test}", flush=True)
            if not caught:
                missed.append(bug.name)
    print(f"{len(chosen) - len(missed)} of {len(chosen)} planted bugs caught")
    if missed:
        raise SystemExit("Add a test for: " + ", ".join(missed))


if __name__ == "__main__":
    main()
