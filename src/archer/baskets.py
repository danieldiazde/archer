"""Offline portfolio comparison. Every strategy receives the same investable panel."""

import argparse
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import stdev

from .allocation import EqualWeight, InverseVolatility, TopTwo
from .capital import MxnAccount, capital_arguments, print_mxn
from .compare import _history, read_bars, write_comparisons
from .ledger import Bar
from .portfolio import (
    AssetView,
    Holding,
    Portfolio,
    PortfolioSnapshot,
    PortfolioStrategy,
    Proposal,
    decide,
    settle,
)
from .strategy import Abstain


@dataclass(frozen=True)
class BasketPlan:
    strategy: PortfolioStrategy
    interval: int | None = 21
    daily_expense: float = 0.0

    def __post_init__(self) -> None:
        if self.interval is not None and (
            type(self.interval) is not int or self.interval < 1
        ):
            raise ValueError("Invalid interval.")
        if not math.isfinite(self.daily_expense) or self.daily_expense < 0:
            raise ValueError("Invalid daily expense.")


def _panel(bars: Sequence[Bar], proxy: bool) -> list[tuple[Bar, ...]]:
    by_asset: dict[str, list[Bar]] = {}
    for item in bars:
        b = Bar.model_validate(item)
        if proxy and (
            b.open != b.close or b.split != 1 or b.dividend_per_old_share != 0
        ):
            raise ValueError(
                "Close proxy requires a single adjusted price and no actions."
            )
        by_asset.setdefault(b.asset, []).append(b)
    if not by_asset:
        raise ValueError("No bars.")
    columns = [by_asset[k] for k in sorted(by_asset)]
    if len({len(c) for c in columns}) != 1:
        raise ValueError("Incomplete panel.")
    panel = list(zip(*columns, strict=True))
    for row in panel:
        if len({(b.session, b.cash_return_bp) for b in row}) != 1:
            raise ValueError("Sessions and cash rates must match.")
    return panel


def _snapshot(
    name: str, book: Portfolio, i: int, levels: list[list[float]]
) -> PortfolioSnapshot:
    views = []
    nav = book.nav
    for h, x in zip(book.holdings, levels, strict=True):
        vol = (
            stdev(x[j] / x[j - 1] - 1 for j in range(i - 62, i + 1))
            if i >= 63
            else None
        )
        views.append(
            AssetView(
                asset=h.asset,
                current_weight_bp=10000 * (h.shares * h.close / nav),
                return_252=x[i] / x[i - 252] - 1 if i >= 252 else None,
                volatility_63=vol,
            )
        )
    return PortfolioSnapshot(
        snapshot_id=f"{name}-{book.session}", as_of=book.session, assets=tuple(views)
    )


def compare_baskets(
    bars: Sequence[Bar],
    output: Path,
    *,
    first_fill: date,
    candidates: Mapping[str, BasketPlan],
    capital: float | MxnAccount = 100000,
    cost_bp: float = 10,
    close_proxy: bool = False,
) -> dict[str, dict[str, float]]:
    plans = {
        "cash": BasketPlan(EqualWeight(0), None),
        "buy_hold": BasketPlan(EqualWeight(), None),
        "equal": BasketPlan(EqualWeight()),
    }
    for name, plan in candidates.items():
        if name in plans or not re.fullmatch("[a-z][a-z0-9_]*", name):
            raise ValueError("Invalid or reserved book name.")
        plans[name] = plan
    if not math.isfinite(cost_bp) or not 0 <= cost_bp < 10000:
        raise ValueError("Invalid fee rate.")
    panel = _panel(bars, close_proxy)
    dates = [r[0].session for r in panel]
    start = dates.index(first_fill)
    if start < 1 or len(panel) - start < 2:
        raise ValueError("Need an opening mark and at least two sessions.")
    levels = [_history(column) for column in zip(*panel, strict=True)]
    sessions = dates[start - 1 :]
    account = None
    if isinstance(capital, MxnAccount):
        account = capital
        capital = account.fund(sessions, list(plans))
    initial = Portfolio(
        session=dates[start - 1],
        cash=capital,
        holdings=tuple(
            Holding(asset=b.asset, shares=0, close=b.close) for b in panel[start - 1]
        ),
    )
    output.mkdir(parents=True, exist_ok=False)
    books = dict.fromkeys(plans, initial)
    wealth = {k: [float(capital)] for k in plans}
    fees = dict.fromkeys(plans, 0.0)
    turnover = dict.fromkeys(plans, 0.0)
    with (output / "events.jsonl").open("x", encoding="utf8") as log:
        log.write(
            json.dumps(
                {
                    "opening": initial.model_dump(mode="json"),
                    "books": list(plans),
                    "cost_bp": cost_bp,
                }
            )
            + "\n"
        )
        for day in range(len(panel) - start):
            i = start + day - 1
            orders: dict[str, Proposal] = {}
            for k, plan in plans.items():
                if day == 0 or (plan.interval is not None and day % plan.interval == 0):
                    view = _snapshot(k, books[k], i, levels)
                    orders[k] = decide(plan.strategy, view)
                    log.write(
                        json.dumps(
                            {
                                "book": k,
                                "snapshot": view.model_dump(mode="json"),
                                "order": orders[k].model_dump(mode="json"),
                            }
                        )
                        + "\n"
                    )
                else:
                    orders[k] = Abstain(kind="abstain", snapshot_id=f"{k}-{dates[i]}")
            # No strategy gets a callback after the next opening prices are visible.
            market = panel[i + 1]
            log.write(
                json.dumps({"market": [b.model_dump(mode="json") for b in market]})
                + "\n"
            )
            for k, order in orders.items():
                fill = settle(books[k], order, market, cost_bp)
                books[k] = fill.after
                fees[k] += fill.fee
                turnover[k] += fill.turnover
                net = fill.after.nav - (day + 1) * plans[k].daily_expense
                if net <= 0:
                    raise ValueError("Expenses exhausted economic wealth.")
                wealth[k].append(fill.after.nav)
                log.write(
                    json.dumps(
                        {
                            "book": k,
                            "snapshot_id": order.snapshot_id,
                            "fill": fill.model_dump(mode="json"),
                        }
                    )
                    + "\n"
                )
    n = len(panel) - start
    scores = write_comparisons(
        output,
        sessions,
        wealth,
        fees=fees,
        turnover=turnover,
        daily_usd={k: p.daily_expense for k, p in plans.items()},
        references=("cash", "buy_hold", "equal"),
        account=account,
    )
    digest = hashlib.sha256()
    for row in panel:
        for b in row:
            digest.update((b.model_dump_json() + "\n").encode())
    report = dict(
        assets=[h.asset for h in initial.holdings],
        first_fill=str(first_fill),
        last_mark=str(dates[-1]),
        execution="next_adjusted_close_proxy" if close_proxy else "next_open",
        sessions=n,
        capital=capital,
        cost_bp=cost_bp,
        bar_sha256=digest.hexdigest(),
        plans={
            k: dict(
                strategy=type(p.strategy).__qualname__,
                interval=p.interval,
                daily_expense=p.daily_expense,
                budget_bp=p.strategy.budget_bp
                if isinstance(p.strategy, EqualWeight)
                else None,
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bars", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first-fill", type=date.fromisoformat, required=True)
    capital_arguments(parser)
    parser.add_argument("--cost-bp", type=float, default=10)
    parser.add_argument("--close-proxy", action="store_true")
    args = parser.parse_args()
    scores = compare_baskets(
        read_bars(args.bars),
        args.output,
        first_fill=args.first_fill,
        capital=args.capital if args.capital is not None else 100000,
        cost_bp=args.cost_bp,
        close_proxy=args.close_proxy,
        candidates={
            "top_two": BasketPlan(TopTwo()),
            "inverse_vol": BasketPlan(InverseVolatility()),
        },
    )
    if isinstance(args.capital, MxnAccount):
        print_mxn(args.capital, scores)
        return
    print("Book            Net profit    vs buy/hold       vs equal    Max drawdown")
    for k, s in scores.items():
        print(
            f"{k:<12} {s['net_profit']:>13,.2f} {s['vs_buy_hold']:>14,.2f} {s['vs_equal']:>14,.2f} {s['max_drawdown_pct']:>14.2f}%"
        )


if __name__ == "__main__":
    main()
