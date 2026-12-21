"""Value USD paper books against an independent, equally funded MXN alternative."""

import argparse
import csv
import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field

from .journal import load_object
from .strategy import Identifier, _Contract


class Mark(_Contract):
    session: date
    mxn_per_usd: float = Field(gt=0)
    outside_index: float = Field(gt=0)


class Series(_Contract):
    kind: Literal["series"]
    source: Identifier
    marks: tuple[Mark, ...] = Field(min_length=1)


class Scenario(_Contract):
    kind: Literal["scenario"]
    mxn_per_usd: float = Field(gt=0)
    annual_effective_pct: float = Field(gt=-100)


class Expense(_Contract):
    """An additional externally paid peso expense, assigned to a single book."""

    session: date
    book: Identifier
    amount_mxn: float = Field(gt=0)


class MxnAccount(_Contract):
    initial_mxn: float = Field(gt=0)
    fx_fee_bp: float = Field(ge=0, lt=10000)
    benchmark: Series | Scenario = Field(discriminator="kind")
    expenses: tuple[Expense, ...] = ()

    @classmethod
    def read(cls, filename: str) -> "MxnAccount":
        try:
            raw = Path(filename).read_bytes()
        except OSError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from exc
        load_object(raw)  # Reject duplicate keys before strict JSON date parsing.
        return cls.model_validate_json(raw)

    @property
    def fx_factor(self) -> float:
        return 1 - self.fx_fee_bp / 10000

    def marks(self, sessions: Sequence[date]) -> tuple[Mark, ...]:
        b = self.benchmark
        if isinstance(b, Series):
            if [m.session for m in b.marks] != list(sessions):
                raise ValueError(
                    "Expected one ordered MXN mark per session including opening."
                )
            return b.marks
        return tuple(
            Mark(
                session=d,
                mxn_per_usd=b.mxn_per_usd,
                outside_index=(1 + b.annual_effective_pct / 100)
                ** ((d - sessions[0]).days / 365),
            )
            for d in sessions
        )

    def fund(self, sessions: Sequence[date], books: Sequence[str]) -> float:
        """Only the opening exchange rate enters the trading book."""
        allowed = set(sessions[1:])
        if any(e.session not in allowed or e.book not in books for e in self.expenses):
            raise ValueError(
                "Expense must reference a known book and execution session."
            )
        if isinstance(self.benchmark, Series):
            rate = self.marks(sessions)[0].mxn_per_usd
        else:
            rate = self.benchmark.mxn_per_usd
        return self.initial_mxn * self.fx_factor / rate


def capital_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--capital", type=float, help="Starting USD (default 100000).")
    group.add_argument(
        "--mxn-account",
        dest="capital",
        type=MxnAccount.read,
        help="JSON with starting MXN, FX costs and outside benchmark.",
    )


def drawdown_pct(values: Sequence[float]) -> float:
    peak = values[0]
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        worst = max(worst, 1 - value / peak)
    return 100 * worst


def write_mxn(
    output: Path,
    account: MxnAccount,
    sessions: Sequence[date],
    broker_navs: dict[str, list[float]],
    daily_usd: dict[str, float],
    scores: dict[str, dict[str, float]],
) -> None:
    """Convert broker NAV after trading fees, before external operating expenses."""
    marks = account.marks(sessions)
    start = account.initial_mxn
    charges: dict[tuple[str, date], float] = defaultdict(float)
    for e in account.expenses:
        charges[e.book, e.session] += e.amount_mxn

    with (output / "mxn.csv").open("x", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "session",
                "book",
                "mxn_per_usd",
                "expenses_mxn",
                "wealth_mxn",
                "outside_wealth_mxn",
                "vs_outside_mxn",
            ]
        )
        for book, navs in broker_navs.items():
            # Opening mark precedes both conversions. Later marks estimate a single
            # return conversion at that close, never a recurring withdrawal.
            path = [start]
            expenses = 0.0
            writer.writerow(
                [sessions[0], book, marks[0].mxn_per_usd, 0, start, start, 0]
            )
            for mark, nav in zip(marks[1:], navs[1:], strict=True):
                fx = mark.mxn_per_usd
                expenses += daily_usd[book] * fx + charges.get((book, mark.session), 0)
                wealth = nav * fx * account.fx_factor - expenses
                outside = start * (mark.outside_index / marks[0].outside_index)
                if not (0 < wealth < math.inf and 0 < outside < math.inf):
                    raise ValueError("Invalid or exhausted peso wealth.")
                path.append(wealth)
                writer.writerow(
                    [
                        mark.session,
                        book,
                        fx,
                        expenses,
                        wealth,
                        outside,
                        wealth - outside,
                    ]
                )
            # Translate USD gains at the final rate, assigning the interaction
            # between returns and FX to portfolio P&L. Trading fees are embedded.
            scores[book].update(
                entry_fx_fee_mxn=start * account.fx_fee_bp / 10000,
                exit_fx_fee_mxn=navs[-1] * fx * account.fx_fee_bp / 10000,
                currency_pnl_mxn=navs[0] * (fx - marks[0].mxn_per_usd),
                portfolio_pnl_mxn=(navs[-1] - navs[0]) * fx,
                ending_wealth_mxn=wealth,
                net_profit_mxn=wealth - start,
                return_mxn_pct=100 * (wealth / start - 1),
                max_drawdown_mxn_pct=drawdown_pct(path),
                expenses_mxn=expenses,
                outside_wealth_mxn=outside,
                vs_outside_mxn=wealth - outside,
            )
    for row in scores.values():
        row["vs_buy_hold_mxn"] = (
            row["ending_wealth_mxn"] - scores["buy_hold"]["ending_wealth_mxn"]
        )


def print_mxn(account: MxnAccount, scores: dict[str, dict[str, float]]) -> None:
    print(
        f"MXN · {account.benchmark.kind} · starting capital {account.initial_mxn:,.2f}"
    )
    print("Book            Net profit     vs outside    vs buy/hold    Max drawdown")
    for k, s in scores.items():
        print(
            f"{k:<12} {s['net_profit_mxn']:>13,.2f} {s['vs_outside_mxn']:>14,.2f} "
            f"{s['vs_buy_hold_mxn']:>14,.2f} {s['max_drawdown_mxn_pct']:>14.2f}%"
        )
