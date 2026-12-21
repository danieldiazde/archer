"""Long-only paper portfolios. All legs draw from one cash account."""

from datetime import date
from math import fsum, isclose, isfinite
from typing import Self

from pydantic import Field, model_validator

from .ledger import Bar
from .sessions import advance
from .strategy import Abstain, Identifier, Policy, WeightBP, _Contract


class AssetView(_Contract):
    asset: Identifier
    current_weight_bp: float = Field(ge=0, le=10000)
    return_252: float | None = Field(default=None, gt=-1)
    volatility_63: float | None = Field(default=None, ge=0)


class PortfolioSnapshot(_Contract):
    snapshot_id: Identifier
    as_of: date
    assets: tuple[AssetView, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_positions(self) -> Self:
        if len({v.asset for v in self.assets}) != len(self.assets):
            raise ValueError("Duplicate asset in observation.")
        if fsum(v.current_weight_bp for v in self.assets) > 10000 + 1e-8:
            raise ValueError("Observed weights exceed capital.")
        return self


class Weight(_Contract):
    asset: Identifier
    bp: WeightBP


class Allocation(_Contract):
    snapshot_id: Identifier
    weights: tuple[Weight, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def budget(self) -> Self:
        if len({w.asset for w in self.weights}) != len(self.weights):
            raise ValueError("Duplicate asset.")
        if sum(w.bp for w in self.weights) > 10000:
            raise ValueError("Target exceeds the available budget.")
        return self


Proposal = Allocation | Abstain
PortfolioStrategy = Policy[PortfolioSnapshot, Proposal]


def decide(strategy: PortfolioStrategy, snapshot: PortfolioSnapshot) -> Proposal:
    proposal = strategy.decide(snapshot)
    if isinstance(proposal, Abstain):
        checked: Proposal = Abstain.model_validate(proposal)
    else:
        checked = Allocation.model_validate(proposal)
        if {x.asset for x in checked.weights} != {x.asset for x in snapshot.assets}:
            raise ValueError("Expected every asset, including explicit zero weights.")
    if checked.snapshot_id != snapshot.snapshot_id:
        raise ValueError("Decision belongs to a different snapshot.")
    return checked


class Holding(_Contract):
    asset: Identifier
    shares: float = Field(ge=0)
    close: float = Field(gt=0)


class Portfolio(_Contract):
    session: date
    holdings: tuple[Holding, ...] = Field(min_length=1)
    cash: float = Field(ge=0)

    @property
    def nav(self) -> float:
        return self.cash + fsum(h.shares * h.close for h in self.holdings)

    @model_validator(mode="after")
    def check(self) -> Self:
        if len({h.asset for h in self.holdings}) != len(self.holdings):
            raise ValueError("Duplicate holding.")
        if not 0 < self.nav < float("inf"):
            raise ValueError("Invalid portfolio value.")
        return self


class Settlement(_Contract):
    after: Portfolio
    traded_values: tuple[float, ...]
    fee: float = Field(ge=0)

    @property
    def turnover(self) -> float:
        return fsum(map(abs, self.traded_values))


def _solve(
    stock: list[float], cash: float, targets: list[int], rate: float
) -> tuple[list[float], float]:
    """Find post-fee NAV v with v + rate * sum(abs(w_i*v - stock_i)) = opening NAV."""
    opening = cash + fsum(stock)
    weights = [x / 10000 for x in targets]
    # Long-only weights sum to at most 1 and rate < 1, so the left side is
    # strictly increasing. The feasible root lies between zero and opening NAV.
    lo, hi = 0.0, opening
    if rate:
        for _ in range(60):
            mid = lo + (hi - lo) * 0.5
            if mid == lo or mid == hi:
                break
            cost = rate * fsum(
                abs(w * mid - s) for w, s in zip(weights, stock, strict=True)
            )
            if mid + cost > opening:
                hi = mid
            else:
                lo = mid
    return [w * hi for w in weights], hi * ((10000 - sum(targets)) / 10000)


def settle(
    before: Portfolio, proposal: Proposal, bars: tuple[Bar, ...], cost_bp: float
) -> Settlement:
    """Settle a validated close decision at the next session's opening prices."""
    if not isfinite(cost_bp) or not 0 <= cost_bp < 10000:
        raise ValueError("Invalid fee rate.")
    names = tuple(h.asset for h in before.holdings)
    session = advance(before.session, 1)
    if (
        tuple(b.asset for b in bars) != names
        or any(b.session != session for b in bars)
        or len({b.cash_return_bp for b in bars}) != 1
    ):
        raise ValueError("Mismatched market panel.")
    cash = before.cash * (1 + bars[0].cash_return_bp / 10000) + fsum(
        h.shares * b.dividend_per_old_share
        for h, b in zip(before.holdings, bars, strict=True)
    )
    shares = [h.shares * b.split for h, b in zip(before.holdings, bars, strict=True)]
    initial = [q * b.open for q, b in zip(shares, bars, strict=True)]
    rate = cost_bp / 10000
    if isinstance(proposal, Abstain):
        trades = (0.0,) * len(names)
        residual = cash
    else:
        by_asset = {w.asset: w.bp for w in Allocation.model_validate(proposal).weights}
        if set(by_asset) != set(names):
            raise ValueError("Incomplete target.")
        final, residual = _solve(initial, cash, [by_asset[a] for a in names], rate)
        shares = [v / b.open for v, b in zip(final, bars, strict=True)]
        trades = tuple(v - s for v, s in zip(final, initial, strict=True))
    fee = rate * fsum(map(abs, trades))
    if not isclose(
        residual + fsum(trades) + fee,
        cash,
        rel_tol=1e-12,
        abs_tol=(cash + fsum(initial)) * 1e-12,
    ):
        raise ArithmeticError("Cash, trades and costs do not reconcile.")
    after = Portfolio(
        session=session,
        cash=residual,
        holdings=tuple(
            Holding(asset=b.asset, shares=q, close=b.close)
            for q, b in zip(shares, bars, strict=True)
        ),
    )
    return Settlement(after=after, traded_values=trades, fee=fee)
