"""One historical basket comparison, evaluated under predeclared cost assumptions."""

from datetime import date
from io import StringIO
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..allocation import EqualWeight, InverseVolatility, TopTwo, TrendToCash
from ..baskets import BasketPlan, compare_baskets
from ..capital import MxnAccount
from ..compare import parse_bars
from ..strategy import Identifier, _Contract

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class Arm(_Contract):
    rule: Literal["equal", "top_two", "inverse_vol", "trend_cash"]
    interval: int = Field(gt=0)

    def build(self) -> BasketPlan:
        rules = {
            "equal": EqualWeight,
            "top_two": TopTwo,
            "inverse_vol": InverseVolatility,
            "trend_cash": TrendToCash,
        }
        return BasketPlan(rules[self.rule](), self.interval)


class Plan(_Contract):
    experiment: Key
    family: Key
    informed_by: tuple[Key, ...] = ()
    hypothesis: Identifier
    source: Identifier
    first_fill: date
    last_mark: date
    control: Arm
    candidate: Arm
    cost_bp: float = Field(gt=0, lt=10000)
    stress_bp: float = Field(gt=0, lt=10000)
    hurdle_bp: float = Field(ge=0)
    drawdown_budget_pct: float = Field(gt=0, le=100)
    account: MxnAccount
    other_sizes_mxn: tuple[Annotated[float, Field(gt=0)], ...] = ()

    @model_validator(mode="after")
    def validate_design(self) -> Self:
        if self.first_fill >= self.last_mark or self.cost_bp >= self.stress_bp:
            raise ValueError("Require ordered dates and a higher stress cost.")
        a, b = self.control, self.candidate
        changes = (a.rule != b.rule) + (a.interval != b.interval)
        if changes != 1:
            raise ValueError("Change exactly one of rule or review interval.")
        sizes = (self.account.initial_mxn, *self.other_sizes_mxn)
        if len(set(sizes)) != len(sizes):
            raise ValueError("Duplicate capital scenario.")
        if len(set(self.informed_by)) != len(self.informed_by):
            raise ValueError("Duplicate evidence.")
        return self


def evaluate(plan: Plan, raw: bytes, output: Path) -> dict:
    """Use fresh rules in every replay. Nothing from the registry enters a decision."""
    bars = parse_bars(StringIO(raw.decode("utf8"), newline=""))
    if not bars or max(b.session for b in bars) != plan.last_mark:
        raise ValueError("Panel must end at the registered last mark.")

    def replay(label: str, cost: float, capital: float | MxnAccount):
        return compare_baskets(
            bars,
            output / label,
            first_fill=plan.first_fill,
            cost_bp=cost,
            capital=capital,
            candidates={
                "control": plan.control.build(),
                "candidate": plan.candidate.build(),
            },
        )

    def normalized(label: str, cost: float) -> dict:
        # The built-in policies use fractional shares and no fixed costs.
        # Re-simulate at each trading rate so that subsequent balances reflect fees.
        starting_usd = 10000.0
        scores = replay(label, cost, starting_usd)
        a, b = scores["control"], scores["candidate"]
        control = a["net_profit"] / starting_usd
        candidate = b["net_profit"] / starting_usd
        return dict(
            control_pct=100 * control,
            candidate_pct=100 * candidate,
            gap_bp=10000 * (candidate - control),
            control_drawdown_pct=a["max_drawdown_pct"],
            candidate_drawdown_pct=b["max_drawdown_pct"],
        )

    frictionless = normalized("frictionless", 0)
    net = normalized("net", plan.cost_bp)
    stress = normalized("stress", plan.stress_bp)
    accounts = []
    for i, size in enumerate((plan.account.initial_mxn, *plan.other_sizes_mxn)):
        account = plan.account.model_copy(update={"initial_mxn": size})
        scores = replay(f"account_{i}", plan.cost_bp, account)
        a, b = scores["control"], scores["candidate"]
        accounts.append(
            dict(
                initial_mxn=size,
                control_pct=a["return_mxn_pct"],
                candidate_pct=b["return_mxn_pct"],
                gap_bp=100 * (b["return_mxn_pct"] - a["return_mxn_pct"]),
                candidate_profit_mxn=b["net_profit_mxn"],
                vs_outside_mxn=b["vs_outside_mxn"],
                vs_buy_hold_mxn=b["vs_buy_hold_mxn"],
                candidate_drawdown_pct=b["max_drawdown_mxn_pct"],
            )
        )
    return dict(
        evidence="historical_development",
        primary_bp=net["gap_bp"],
        clears_hurdle=net["gap_bp"] > plan.hurdle_bp,
        within_budget=net["candidate_drawdown_pct"] <= plan.drawdown_budget_pct,
        frictionless=frictionless,
        net=net,
        stress=stress,
        accounts=accounts,
    )
