"""One research book on an evolving set of securities. No inferred delisting prices."""

import hashlib
from dataclasses import dataclass
from math import fsum

from ..portfolio import (
    Allocation,
    AssetView,
    Holding,
    Portfolio,
    PortfolioSnapshot,
    PortfolioStrategy,
    Proposal,
    Weight,
    decide,
    settle,
)
from ..strategy import Abstain
from .events import Tape, latest
from .screen import Screen


@dataclass(frozen=True)
class Account:
    cash: float
    holdings: tuple[Holding, ...] = ()

    @property
    def nav(self) -> float:
        return self.cash + fsum(h.shares * h.close for h in self.holdings)


@dataclass(frozen=True)
class Mark:
    account: Account
    traded_usd: dict[str, float]
    proceeds: dict[str, float]
    fee: float


def identity(view: Screen, account: Account) -> str:
    digest = hashlib.sha256(view.model_dump_json().encode())
    digest.update(str(account.cash).encode())
    for h in account.holdings:
        digest.update(h.model_dump_json().encode())
    return digest.hexdigest()


def propose(
    view: Screen, account: Account, policy: PortfolioStrategy, due: bool
) -> Proposal:
    """A liquidation is an explicit, account-bound order, even with no candidates."""
    if not view.complete:
        raise ValueError("Incomplete universe coverage.")
    stamp = identity(view, account)
    if account.nav == 0 or not due or (not view.eligible and not account.holdings):
        return Abstain(kind="abstain", snapshot_id=stamp)
    if not view.eligible:
        return Allocation(
            snapshot_id=stamp,
            weights=tuple(Weight(asset=h.asset, bp=0) for h in account.holdings),
        )
    weights = {
        h.asset: 10000 * (h.shares * h.close / account.nav) for h in account.holdings
    }
    assets = tuple(
        AssetView(
            asset=r.listing.sid,
            current_weight_bp=weights.get(r.listing.sid, 0.0),
            return_252=r.return_252,
            volatility_63=r.volatility_63,
        )
        for r in view.rows
        if r.reason == "eligible"
    )
    return decide(
        policy,
        PortfolioSnapshot(snapshot_id=stamp, as_of=view.session, assets=assets),
    )


def execute(
    tape: Tape,
    account: Account,
    view: Screen,
    order: Proposal,
    cost_bp: float,
) -> Mark:
    """Only a locked decision can reach the following session. Stop on unpriceable exposure."""
    if not view.complete:
        raise ValueError("Incomplete universe coverage.")
    if order.snapshot_id != identity(view, account):
        raise ValueError("Stale decision.")
    held = {h.asset: h for h in account.holdings}
    eligible = set(view.eligible)
    targets: dict[str, int] = {}
    if isinstance(order, Allocation):
        targets = {w.asset: w.bp for w in Allocation.model_validate(order).weights}
        if eligible:
            if set(targets) != eligible:
                raise ValueError("Unmatched eligibility.")
        elif set(targets) != set(held) or any(targets.values()):
            raise ValueError("Expected zero targets for all remaining holdings.")
    elif held.keys() - eligible:
        raise ValueError("Abstention conflicts with a required exit.")
    for row in view.rows:
        if row.reason == "zero_volume" and row.listing.sid in held:
            raise ValueError(
                f"{row.listing.sid}: held security lacks a valid observation."
            )
    tape.observe(view.trade_on)
    proceeds: dict[str, float] = {}
    prior = []
    bars = []
    for sid in sorted(set(held) | {k for k, v in targets.items() if v}):
        h = tape.history[sid]
        state = latest(h.listings, view.trade_on)
        if state is None or state.state == "halted":
            raise ValueError(
                f"{sid}: trading unavailable, cannot infer a fill or mark."
            )
        if state.state != "active":
            if (
                targets.get(sid)
                or state.available_at > view.as_of
                or state.cash_per_share is None
                or state.effective != view.trade_on
            ):
                raise ValueError(f"{sid}: unresolved terminal event.")
            proceeds[sid] = held[sid].shares * state.cash_per_share
            continue
        quote = h.quotes.get(view.trade_on)
        if quote is None or quote.volume <= 0:
            raise ValueError(f"{sid}: missing or inactive next session.")
        prior.append(held.get(sid, Holding(asset=sid, shares=0, close=quote.open)))
        bars.append(quote.bar())
    cash = account.cash + fsum(proceeds.values())
    if not prior or (cash == 0 and not any(h.shares for h in prior)):
        return Mark(Account(cash), {}, proceeds, 0.0)
    before = Portfolio(session=view.session, holdings=tuple(prior), cash=cash)
    # A previously owned, still-tradable exit must be sold and incur costs.
    proposal = (
        order
        if isinstance(order, Abstain)
        else Allocation(
            snapshot_id=order.snapshot_id,
            weights=tuple(
                Weight(asset=h.asset, bp=targets.get(h.asset, 0)) for h in prior
            ),
        )
    )
    fill = settle(before, proposal, tuple(bars), cost_bp)
    after = Account(
        fill.after.cash, tuple(h for h in fill.after.holdings if h.shares > 0)
    )
    trades = {p.asset: x for p, x in zip(prior, fill.traded_values, strict=True) if x}
    return Mark(after, trades, proceeds, fill.fee)
