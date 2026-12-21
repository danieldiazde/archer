"""Run paired historical paper books on a common, contiguous XNYS calendar."""

import argparse
import csv
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from pathlib import Path
from statistics import mean, variance

from .baselines import FixedWeight, Reversal, Trend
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
    peak = navs[0]
    worst = 0.0
    for value in navs:
        peak = max(peak, value)
        worst = max(worst, 1 - value / peak)
    return {
        "ending_wealth": navs[-1],
        "net_profit": navs[-1] - navs[0],
        "fees": fees,
        "operating_expenses": expense,
        "traded_value": turnover,
        "max_drawdown_pct": 100 * worst,
        "cer_pct": 100 * 252 * (mean(returns) - 1.5 * variance(returns)),
    }


def write_comparisons(
    output: Path,
    sessions: Sequence[date],
    navs: dict[str, list[float]],
    scores: dict[str, dict[str, float]],
    references: tuple[str, ...],
) -> None:
    """Add paired contrasts and export aligned economic wealth, including opening NAV."""
    for row in scores.values():
        for ref in references:
            row[f"vs_{ref}"] = row["ending_wealth"] - scores[ref]["ending_wealth"]
            row[f"cer_vs_{ref}_bp"] = 100 * (row["cer_pct"] - scores[ref]["cer_pct"])
    with (output / "wealth.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["session", *navs])
        for j, session in enumerate(sessions):
            writer.writerow([session, *(navs[k][j] for k in navs)])


def compare(
    bars: Sequence[Bar],
    output: Path,
    *,
    first_fill: date,
    candidates: Mapping[str, Plan],
    capital: float = 100000,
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
            # Expenses come from an external research budget. Subtract once from economic wealth.
            net = fill.after.nav - (day + 1) * plans[name].daily_expense
            if net <= 0:
                raise ValueError("Expenses exhausted economic wealth.")
            navs[name].append(net)
            fees[name] += fill.fee
            turnover[name] += abs(fill.traded_value)
    n = len(tape) - start
    scores = {
        k: _score(navs[k], fees[k], turnover[k], n * plans[k].daily_expense)
        for k in plans
    }
    write_comparisons(
        output,
        [b.session for b in tape[start - 1 :]],
        navs,
        scores,
        ("cash", "buy_hold", "fixed60"),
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
    (output / "report.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    return scores


def read_bars(path: Path) -> list[Bar]:
    fields = [
        "asset",
        "session",
        "open",
        "close",
        "split",
        "dividend_per_old_share",
        "cash_return_bp",
    ]
    with path.open(encoding="utf8", newline="") as stream:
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
    parser.add_argument("--capital", type=float, default=100000)
    parser.add_argument("--cost-bp", type=float, default=10)
    args = parser.parse_args()
    bars = read_bars(args.bars)
    if sum(b.session < args.first_fill for b in bars) < 253:
        parser.error("Supply 253 prior closes to compute the first trend signal.")
    scores = compare(
        bars,
        args.output,
        first_fill=args.first_fill,
        capital=args.capital,
        cost_bp=args.cost_bp,
        candidates={"trend": Plan(Trend()), "reversal": Plan(Reversal())},
    )
    print("Book            Net profit    vs buy/hold     vs fixed60    Max drawdown")
    for name, row in scores.items():
        print(
            f"{name:<12} {row['net_profit']:>13,.2f} {row['vs_buy_hold']:>14,.2f} {row['vs_fixed60']:>14,.2f} {row['max_drawdown_pct']:>14.2f}%"
        )


if __name__ == "__main__":
    main()
