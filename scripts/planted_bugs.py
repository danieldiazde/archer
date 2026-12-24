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


@dataclass(frozen=True)
class Bug:
    name: str
    file: str
    find: str
    replace: str


BUGS = (
    # Settlement
    Bug(
        "dividends-paid-twice",
        "portfolio.py",
        "h.shares * b.dividend_per_old_share",
        "2 * h.shares * b.dividend_per_old_share",
    ),
    Bug(
        "fees-ten-times-too-low",
        "portfolio.py",
        "rate = cost_bp / 10000",
        "rate = cost_bp / 100000",
    ),
    Bug(
        "split-ignored",
        "portfolio.py",
        "[h.shares * b.split for",
        "[h.shares for",
    ),
    Bug(
        "fills-at-the-close",
        "portfolio.py",
        "initial = [q * b.open for",
        "initial = [q * b.close for",
    ),
    Bug(
        "cash-interest-dropped",
        "portfolio.py",
        "before.cash * (1 + bars[0].cash_return_bp / 10000)",
        "before.cash",
    ),
    Bug(
        "cash-alarm-disabled",
        "portfolio.py",
        "abs_tol=(cash + fsum(initial)) * 1e-12",
        "abs_tol=(cash + fsum(initial)) / 1e-12",
    ),
    # Allocation rules
    Bug(
        "trend-invests-at-zero",
        "allocation.py",
        "slot if view.return_252 > 0 else",
        "slot if view.return_252 >= 0 else",
    ),
    Bug(
        "volatility-weights-not-inverted",
        "allocation.py",
        "scores.append(1 / view.volatility_63)",
        "scores.append(view.volatility_63)",
    ),
    Bug(
        "worst-two-instead-of-top-two",
        "allocation.py",
        "ranks.append((-view.return_252,",
        "ranks.append((view.return_252,",
    ),
    # Information and timing
    Bug(
        "signal-sees-the-next-close",
        "baskets.py",
        "view = _snapshot(k, books[k], i, levels)",
        "view = _snapshot(k, books[k], i + 1, levels)",
    ),
    Bug(
        "decision-accepted-at-the-bell",
        "core.py",
        "if now >= deadline:",
        "if now > deadline:",
    ),
    Bug(
        "slow-download-crosses-the-bell",
        "core.py",
        "if not now <= locked < deadline:",
        "if not now <= locked <= deadline:",
    ),
    Bug(
        "missed-session-accepted",
        "core.py",
        'if previous["next_open"] != str(session):',
        "if False:",
    ),
    Bug(
        "five-session-trend-runs-every-six",
        "core.py",
        '"trend_5": Arm(rule="trend_cash", interval=5)',
        '"trend_5": Arm(rule="trend_cash", interval=6)',
    ),
    # Vendor revisions
    Bug(
        "revision-limit-doubled",
        "revisions.py",
        "LIMIT_BP = 10",
        "LIMIT_BP = 20",
    ),
    Bug(
        "revision-limit-halved",
        "revisions.py",
        "LIMIT_BP = 10",
        "LIMIT_BP = 5",
    ),
    Bug(
        "distribution-change-skips-review",
        "revisions.py",
        'if field == "dividend_per_old_share" or gap',
        "if gap",
    ),
    Bug(
        "any-token-accepted",
        "revisions.py",
        "if accept != token:",
        "if accept is None:",
    ),
    Bug(
        "split-can-be-accepted",
        "revisions.py",
        "if abs(shift) > LIMIT_BP / 10000:",
        "if False:",
    ),
    Bug(
        "late-dividend-on-the-wrong-holdings",
        "core.py",
        'WHERE session < ? "',
        'WHERE session <= ? "',
    ),
    Bug(
        "late-dividend-never-paid",
        "core.py",
        'cash = state["cash"] + owed[key]',
        'cash = state["cash"]',
    ),
    # Research verdicts
    Bug(
        "tie-clears-the-hurdle",
        "experiments/study.py",
        'net["gap_bp"] > plan.hurdle_bp',
        'net["gap_bp"] >= plan.hurdle_bp',
    ),
    Bug(
        "drawdown-read-from-the-control",
        "experiments/study.py",
        'net["candidate_drawdown_pct"] <= plan',
        'net["control_drawdown_pct"] <= plan',
    ),
    Bug(
        "drawdown-tie-rejected",
        "experiments/study.py",
        "<= plan.drawdown_budget_pct",
        "< plan.drawdown_budget_pct",
    ),
    Bug(
        "excluded-year-enters-the-study",
        "core.py",
        "if bar.session <= end:",
        "if True:",
    ),
    # Forecast log and scoring
    Bug(
        "forecast-accepted-after-the-bell",
        "forecasts/log.py",
        "if not closed <= now < opens:",
        "if not closed <= now:",
    ),
    Bug(
        "outcome-recorded-early",
        "forecasts/log.py",
        "if now < market_hours(o.question.last_session)[1]:",
        "if False:",
    ),
    Bug(
        "log-edits-go-unnoticed",
        "forecasts/log.py",
        "if seq != i or _digest(previous, raw) != digest:",
        "if seq != i:",
    ),
    Bug(
        "overnight-jump-earns-credit",
        "forecasts/arms.py",
        "np.log(self.close.loc[last] / self.open.loc[window[0]])",
        "np.log(self.close.loc[last] / self.close.loc[origin])",
    ),
    Bug(
        "momentum-trains-on-the-future",
        "forecasts/arms.py",
        "opens, closes = np.log(h.open.loc[:as_of]), np.log(h.close.loc[:as_of])",
        "opens, closes = np.log(h.open), np.log(h.close)",
    ),
    Bug(
        "arms-scored-on-different-questions",
        "forecasts/score.py",
        "answers[control].keys() & answers[candidate].keys(),",
        "answers[control].keys(),",
    ),
    Bug(
        "assets-counted-as-separate-days",
        "forecasts/score.py",
        'daily = by_day.groupby("day").mean()',
        'daily = by_day.drop(columns="day")',
    ),
    Bug(
        "log-forecast-level-not-corrected",
        "models/log_har.py",
        "values = self.scale_ * np.exp(",
        "values = np.exp(",
    ),
    Bug(
        "retry-overwrites-an-answer",
        "forecasts/daily.py",
        'if f.body.status != "failed"\n    }',
        "if False\n    }",
    ),
    # Filing events
    Bug(
        "filing-read-before-it-was-public",
        "events/edgar.py",
        "ready = known + READING_TIME",
        "ready = known - READING_TIME * 40",
    ),
    Bug(
        "filing-clock-runs-early",
        "events/edgar.py",
        "return datetime.fromisoformat(accepted)",
        "return datetime.fromisoformat(accepted) - timedelta(hours=10)",
    ),
    Bug(
        "event-return-starts-at-the-close",
        "events/study.py",
        "- opens.shift(-1)",
        '- np.log(frame["Adj Close"])',
    ),
    Bug(
        "winners-compared-with-zero",
        "events/study.py",
        "return hit - quiet.mean() if",
        "return hit if",
    ),
    Bug(
        "study-passes-on-one-good-half",
        "events/study.py",
        '> COST_BP and all(sign * p["mean_bp"] > 0 for p in parts)',
        "> COST_BP",
    ),
    Bug(
        "study-ignores-costs",
        "events/study.py",
        "if edge > COST_BP and",
        "if edge > 0 and",
    ),
    # Earnings study
    Bug(
        "buys-before-the-reaction-is-known",
        "events/earnings.py",
        "line[str(h)] = later[h][after]",
        "line[str(h)] = later[h][after - 1]",
    ),
    Bug(
        "ranks-against-later-announcements",
        "events/earnings.py",
        "last = np.searchsorted(at, at)",
        "last = np.full(len(at), len(at))",
    ),
    Bug(
        "ranks-against-the-same-day",
        "events/earnings.py",
        "last = np.searchsorted(at, at)",
        'last = np.searchsorted(at, at, side="right")',
    ),
    Bug(
        "group-uses-later-trading",
        "events/earnings.py",
        "np.median(dollars[before - PAST + 1 : before + 1])",
        "np.median(dollars[before - PAST + 1 : before + 40])",
    ),
    Bug(
        "earnings-study-forgets-costs",
        "events/earnings.py",
        '"net": (gross - cost).to_numpy()',
        '"net": gross.to_numpy()',
    ),
    Bug(
        "stopped-prices-look-complete",
        "events/earnings.py",
        "if len(whole) == h and not whole.all():",
        "if False:",
    ),
    # Release reader
    Bug(
        "spending-limit-checked-too-late",
        "reader/calls.py",
        "if self.spent() + worst > self.monthly_usd:",
        "if self.spent() > self.monthly_usd:",
    ),
    Bug(
        "crashed-call-looks-free",
        "reader/calls.py",
        '"usd": worst,',
        '"usd": 0.0,',
    ),
    Bug(
        "same-release-paid-twice",
        "reader/calls.py",
        'if row.get("reply") is not None and row["problem"] is None:',
        "if False:",
    ),
    Bug(
        "changed-setting-reuses-old-answer",
        "reader/calls.py",
        '"\\0".join((spec.identity(), system, user, occasion))',
        '"\\0".join((spec.name, system, user, occasion))',
    ),
    Bug(
        "another-model-answers-unnoticed",
        "reader/calls.py",
        "if answer.model != spec.name:",
        "if False:",
    ),
    Bug(
        "reader-sees-hidden-text",
        "reader/release.py",
        "(self.unseen if hidden else self.seen).append(data)",
        "self.seen.append(data)",
    ),
    Bug(
        "invented-quotes-count",
        "reader/earnings.py",
        "if k not in unsupported}",
        "}",
    ),
    Bug(
        "reads-releases-the-model-remembers",
        "reader/earnings.py",
        "if published.date() <= model.spec.trained_through:",
        "if False:",
    ),
    # Daily earnings forecasts
    Bug(
        "answers-before-the-reaction",
        "forecasts/earnings.py",
        "== sessions[-2]:",
        "== sessions[-1]:",
    ),
    Bug(
        "settles-against-the-wrong-session",
        "forecasts/earnings.py",
        "i = sessions.index(q.as_of)",
        "i = sessions.index(q.as_of) + 1",
    ),
    Bug(
        "outcome-forgets-the-market",
        "forecasts/earnings.py",
        "np.expm1(own) - np.expm1(other)",
        "np.expm1(own)",
    ),
    Bug(
        "pays-after-the-open",
        "forecasts/earnings.py",
        '"missed_deadline": bool(lines) and clock() >= deadline,',
        '"missed_deadline": False,',
    ),
    Bug(
        "ranking-ignores-costs",
        "forecasts/rank.py",
        ' - table["cost"]\n',
        "\n",
    ),
    Bug(
        "cut-off-answer-is-used",
        "reader/calls.py",
        "if not answer.finished:",
        "if False:",
    ),
    Bug(
        "changed-model-goes-unnoticed",
        "reader/drift.py",
        "min(size, shift) < FALSE_ALARM",
        "min(size, shift) < 0",
    ),
    # The newest close
    Bug(
        "stale-quote-used-as-close",
        "data/daily.py",
        "if not closed <= when < closed + timedelta(hours=1):",
        "if False:",
    ),
    Bug(
        "quote-outside-the-day-accepted",
        "data/daily.py",
        'if not row["Low"] * 0.9999 <= price <= row["High"] * 1.0001:',
        "if False:",
    ),
    # Crowd study
    Bug(
        "jump-explained-by-later-news",
        "events/crowd.py",
        "times[first] <= closes[at]",
        "times[first] <= closes[min(at + 2, len(closes) - 1)]",
    ),
    Bug(
        "jump-defines-its-own-normal",
        "events/crowd.py",
        "move / move.rolling(PAST).std().shift(1)",
        "move / move.rolling(PAST).std()",
    ),
    Bug(
        "crowd-return-starts-at-the-jump",
        "events/crowd.py",
        "own = returns[at, column]",
        "own = returns[at - 1, column]",
    ),
    Bug(
        "stopped-stock-gets-a-return",
        "events/crowd.py",
        "gain.where(later)",
        "gain.ffill()",
    ),
    Bug(
        "crowd-verdict-points-the-wrong-way",
        "events/crowd.py",
        'whole["high_bp"] < 0 and all(p["mean_bp"] < 0 for p in parts)',
        'whole["low_bp"] > 0 and all(p["mean_bp"] > 0 for p in parts)',
    ),
    # Late filing study
    Bug(
        "late-notice-traded-the-same-day",
        "events/late.py",
        'side="right")) - 1',
        'side="left")) - 1',
    ),
    Bug(
        "chronic-late-filers-count-again",
        "events/late.py",
        "filed - before <= QUIET",
        "filed - before <= timedelta(0)",
    ),
    Bug(
        "late-filers-compared-with-each-other",
        "events/crowd.py",
        "            same &= among\n",
        "            same &= among | True\n",
    ),
    Bug(
        "active-stocks-called-thin",
        "events/earnings.py",
        ".median().max())",
        ".median().min())",
    ),
    Bug(
        "broken-price-drops-hidden",
        "events/prices.py",
        "(ratio <= 1 / SUDDEN)",
        "(ratio <= 0)",
    ),
    Bug(
        "missed-split-counts-as-a-gain",
        "events/crowd.py",
        "usable(frame) & ~broken(frame)",
        "usable(frame)",
    ),
    Bug(
        "real-jump-called-broken",
        "events/prices.py",
        "volume <= volume.shift(1)",
        "volume >= 0",
    ),
    # Company table
    Bug(
        "report-known-on-its-filing-day",
        "companies/facts.py",
        "if fact.filed < as_of:",
        "if fact.filed <= as_of:",
    ),
    Bug(
        "past-year-forgets-the-old-months",
        "companies/facts.py",
        "year.value + now.value - before.value",
        "year.value + now.value",
    ),
    Bug(
        "split-counted-twice",
        "companies/facts.py",
        "scaled(last.value, last.filed)",
        "scaled(last.value, last.end)",
    ),
    Bug(
        "year-return-includes-the-last-month",
        "companies/table.py",
        "gain(at - TWELVE, at - MONTH)",
        "gain(at - TWELVE, at)",
    ),
    # Stock score
    Bug(
        "fast-growth-rewarded",
        "companies/score.py",
        "part([-growth], 1)",
        "part([growth], 1)",
    ),
    Bug(
        "unknown-figures-scored-anyway",
        "companies/score.py",
        "mean(axis=1, skipna=False)",
        "mean(axis=1)",
    ),
    Bug(
        "vanished-stocks-left-out",
        "forecasts/stocks.py",
        "elif trusted and advance(q.last_session, PATIENCE) <= session:",
        "elif False:",
    ),
    Bug(
        "score-bought-at-the-old-close",
        "forecasts/stocks.py",
        'entry = float(first["Open"] * first["Adj Close"] / first["Close"])',
        'entry = float(frame["Adj Close"].iloc[at])',
    ),
    Bug(
        "trading-costs-forgotten",
        "forecasts/stocks.py",
        '"against_index": chosen - paid,',
        '"against_index": chosen,',
    ),
    # Nightly crowd warning
    Bug(
        "warning-ignores-the-news",
        "forecasts/crowd.py",
        "kinds = events(data, rows, index)",
        "kinds = events(data, [], index)",
    ),
    Bug(
        "crowd-outcome-starts-a-day-late",
        "forecasts/crowd.py",
        "index.get_loc(day)",
        "index.get_loc(day) + 1",
    ),
    Bug(
        "crowd-settles-on-blank-prices",
        "forecasts/crowd.py",
        "q.last_session <= sessions[-2]",
        "q.last_session <= sessions[-1]",
    ),
    Bug(
        "repeat-reuses-the-first-companies",
        "events/files.py",
        'if c["cik_str"] not in skip]',
        "]",
    ),
    # Single-asset risk limit
    Bug(
        "cap-ignored",
        "risk.py",
        "final_weight_bp=cap_weight(_weight(snapshot, selected), cap_bp)",
        "final_weight_bp=_weight(snapshot, selected)",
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
        result = python("-m", "pytest", "-x", "-q", "-p", "no:cacheprovider")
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
