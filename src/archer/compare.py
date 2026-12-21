"""Run paired historical paper books on a common, contiguous XNYS calendar."""

import argparse
import csv
import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from pathlib import Path
from statistics import mean, variance

from .baselines import FixedWeight, Reversal, Trend
from .capital import MxnAccount, capital_arguments, drawdown_pct, print_mxn, write_mxn
from .ledger import Bar, Book, Ledger, Position
from .risk import review
from .sessions import advance
from .strategy import Abstain, Decision, Snapshot, Strategy, evaluate


@dataclass(frozen=True)
class Plan:
    strategy: Strategy
    # None means one decision at inception. Later sessions still mark and check risk.
    interval: int | None = 21
    daily_expense: float = 0.0
    fixed_weight_bp: int | None = None

    def __post_init__(self) -> None:
        if self.interval is not None and (
            type(self.interval) is not int or self.interval < 1
        ):
            raise ValueError("Invalid interval.")
        if not math.isfinite(self.daily_expense) or self.daily_expense < 0:
            raise ValueError("Invalid expense.")


def _history(bars: Sequence[Bar]) -> list[float]:
    """Wealth index for signals only. Reinvest cash distributions at the close."""
    levels = [1.0]
    for prev, bar in pairwise(bars):
        if bar.asset != prev.asset or bar.session != advance(prev.session, 1):
            raise ValueError("Expected consecutive sessions of the same asset.")
        levels.append(
            levels[-1]
            * ((bar.close * bar.split + bar.dividend_per_old_share) / prev.close)
        )
    return levels


def _score(
    navs: list[float], fees: float, turnover: float, expense: float
) -> dict[str, float]:
    returns = [v / u - 1 for u, v in pairwise(navs)]
    return {
        "ending_wealth": navs[-1],
        "net_profit": navs[-1] - navs[0],
        "fees": fees,
        "operating_expenses": expense,
        "traded_value": turnover,
        "max_drawdown_pct": drawdown_pct(navs),
        "cer_pct": 100 * 252 * (mean(returns) - 1.5 * variance(returns)),
    }


def write_comparisons(
    output: Path,
    sessions: Sequence[date],
    broker_navs: dict[str, list[float]],
    *,
    fees: dict[str, float],
    turnover: dict[str, float],
    daily_usd: dict[str, float],
    references: tuple[str, ...],
    account: MxnAccount | None,
) -> dict[str, dict[str, float]]:
    """Keep broker NAV separate from externally paid expenses in either currency."""
    navs = {
        k: [v - i * daily_usd[k] for i, v in enumerate(path)]
        for k, path in broker_navs.items()
    }
    scores = {
        k: _score(path, fees[k], turnover[k], (len(sessions) - 1) * daily_usd[k])
        for k, path in navs.items()
    }
    for row in scores.values():
        for ref in references:
            row[f"vs_{ref}"] = row["ending_wealth"] - scores[ref]["ending_wealth"]
            row[f"cer_vs_{ref}_bp"] = 100 * (row["cer_pct"] - scores[ref]["cer_pct"])
    with (output / "wealth.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["session", *navs])
        for j, session in enumerate(sessions):
            writer.writerow([session, *(navs[k][j] for k in navs)])
    if account is not None:
        write_mxn(output, account, sessions, broker_navs, daily_usd, scores)
    return scores


def compare(
    bars: Sequence[Bar],
    output: Path,
    *,
    first_fill: date,
    candidates: Mapping[str, Plan],
    capital: float | MxnAccount = 100000,
    cost_bp: float = 10,
) -> dict[str, dict[str, float]]:
    """Freeze all books before each next bar. Reject incomplete comparisons."""
    plans = {
        "cash": Plan(FixedWeight(), None, fixed_weight_bp=0),
        "buy_hold": Plan(FixedWeight(), None, fixed_weight_bp=10000),
        "fixed60": Plan(FixedWeight(), fixed_weight_bp=6000),
    }
    for name, plan in candidates.items():
        if not re.fullmatch("[a-z][a-z0-9_]*", name) or name in plans:
            raise ValueError("Invalid or reserved book name.")
        plans[name] = plan
    tape = tuple(Bar.model_validate(b) for b in bars)
    start = [b.session for b in tape].index(first_fill)
    if start < 1 or len(tape) - start < 2:
        raise ValueError("Need an opening mark and at least two fills.")
    levels = _history(tape)
    sessions = [b.session for b in tape[start - 1 :]]
    account = None
    if isinstance(capital, MxnAccount):
        account = capital
        capital = account.fund(sessions, list(plans))
    prior = tape[start - 1]
    opening = Position(session=prior.session, close=prior.close, shares=0, cash=capital)
    specs = {
        k: Book(
            name=k, asset=prior.asset, initial=opening, cost_bp=cost_bp, cap_bp=10000
        )
        for k in plans
    }
    output.mkdir(parents=True, exist_ok=False)
    books = {k: Ledger(output / f"{k}.jsonl", spec) for k, spec in specs.items()}
    navs = {k: [float(capital)] for k in plans}
    fees = dict.fromkeys(plans, 0.0)
    turnover = dict.fromkeys(plans, 0.0)
    for day in range(len(tape) - start):
        i = start + day - 1
        for name, plan in plans.items():
            book = books[name]
            s = Snapshot(
                snapshot_id=f"{name}-{tape[i].session}",
                asset=prior.asset,
                as_of=tape[i].session,
                current_weight_bp=book.position.weight_bp,
                fixed_weight_bp=plan.fixed_weight_bp,
                return_21=levels[i] / levels[i - 21] - 1 if i >= 21 else None,
                return_252=levels[i] / levels[i - 252] - 1 if i >= 252 else None,
            )
            due = day == 0 or (plan.interval is not None and day % plan.interval == 0)
            decision: Decision = (
                evaluate(plan.strategy, s)
                if due
                else Abstain(kind="abstain", snapshot_id=s.snapshot_id)
            )
            book.lock(review(s, decision, cap_bp=book.book.cap_bp))
        for name, book in books.items():
            fill = book.settle(tape[i + 1])
            net = fill.after.nav - (day + 1) * plans[name].daily_expense
            if net <= 0:
                raise ValueError("Expenses exhausted economic wealth.")
            navs[name].append(fill.after.nav)
            fees[name] += fill.fee
            turnover[name] += abs(fill.traded_value)
    n = len(tape) - start
    scores = write_comparisons(
        output,
        sessions,
        navs,
        fees=fees,
        turnover=turnover,
        daily_usd={k: p.daily_expense for k, p in plans.items()},
        references=("cash", "buy_hold", "fixed60"),
        account=account,
    )
    digest = hashlib.sha256()
    for b in tape:
        digest.update((b.model_dump_json() + "\n").encode())
    report = dict(
        asset=prior.asset,
        first_fill=str(first_fill),
        last_mark=str(tape[-1].session),
        sessions=n,
        capital=capital,
        cost_bp=cost_bp,
        bar_sha256=digest.hexdigest(),
        plans={
            k: dict(
                strategy=type(p.strategy).__qualname__,
                interval=p.interval,
                daily_expense=p.daily_expense,
                fixed_weight_bp=p.fixed_weight_bp,
            )
            for k, p in plans.items()
        },
        scores=scores,
    )
    if account is not None:
        report["mxn_account"] = account.model_dump(mode="json")
    (output / "report.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    return scores


def read_bars(path: Path) -> list[Bar]:
    with path.open(encoding="utf8", newline="") as stream:
        return parse_bars(stream)


def parse_bars(stream: Iterable[str]) -> list[Bar]:
    fields = [
        "asset",
        "session",
        "open",
        "close",
        "split",
        "dividend_per_old_share",
        "cash_return_bp",
    ]
    reader = csv.reader(stream)
    if next(reader, None) != fields:
        raise ValueError(f"Expected columns {fields}")
    bars = []
    for row in reader:
        asset, day, op, close, split, dividend, cash = row
        bars.append(
            Bar(
                asset=asset,
                session=date.fromisoformat(day),
                open=float(op),
                close=float(close),
                split=float(split),
                dividend_per_old_share=float(dividend),
                cash_return_bp=float(cash),
            )
        )
    return bars


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bars", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first-fill", type=date.fromisoformat, required=True)
    capital_arguments(parser)
    parser.add_argument("--cost-bp", type=float, default=10)
    args = parser.parse_args()
    bars = read_bars(args.bars)
    if sum(b.session < args.first_fill for b in bars) < 253:
        parser.error("Supply 253 prior closes to compute the first trend signal.")
    scores = compare(
        bars,
        args.output,
        first_fill=args.first_fill,
        capital=args.capital if args.capital is not None else 100000,
        cost_bp=args.cost_bp,
        candidates={"trend": Plan(Trend()), "reversal": Plan(Reversal())},
    )
    if isinstance(args.capital, MxnAccount):
        print_mxn(args.capital, scores)
        return
    print("Book            Net profit    vs buy/hold     vs fixed60    Max drawdown")
    for name, row in scores.items():
        print(
            f"{name:<12} {row['net_profit']:>13,.2f} {row['vs_buy_hold']:>14,.2f} {row['vs_fixed60']:>14,.2f} {row['max_drawdown_pct']:>14.2f}%"
        )


if __name__ == "__main__":
    main()
