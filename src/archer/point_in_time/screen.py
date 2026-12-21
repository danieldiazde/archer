"""Apply membership, trading status, history and liquidity before the next open."""

from datetime import date, datetime
from itertools import pairwise
from math import prod
from statistics import median, stdev
from typing import Literal

from pydantic import Field

from ..sessions import advance, window
from ..strategy import _Contract
from .events import Fundamental, History, Listing, Membership, Tape, latest


class Rules(_Contract):
    # Shorter windows support coverage diagnostics and simple allocations.
    min_closes: int = Field(default=253, ge=20, le=253)
    order_usd: float = Field(default=100000, gt=0)
    participation_bp: float = Field(default=100, gt=0, le=10000)


Reason = Literal[
    "eligible",
    "unknown_membership",
    "nonmember",
    "halted",
    "bankrupt",
    "acquired",
    "delisted",
    "new_listing",
    "missing_quote",
    "history_gap",
    "zero_volume",
    "illiquid",
]


class Row(_Contract):
    listing: Listing
    membership: Membership | None
    reason: Reason
    median_usd: float | None = None
    return_252: float | None = None
    volatility_63: float | None = None
    facts: tuple[Fundamental, ...] = ()


class Screen(_Contract):
    session: date
    as_of: datetime
    trade_on: date
    rows: tuple[Row, ...]

    @property
    def complete(self) -> bool:
        """Do not select a portfolio from whichever member feeds happened to arrive."""
        return bool(self.rows) and all(
            row.reason not in ("missing_quote", "history_gap", "unknown_membership")
            for row in self.rows
        )

    @property
    def eligible(self) -> tuple[str, ...]:
        return tuple(r.listing.sid for r in self.rows if r.reason == "eligible")


def _screen(
    h: History, listing: Listing, trade_on: date, days: tuple[date, ...], rules: Rules
) -> Row:
    membership = latest(h.membership, trade_on)

    def rejected(reason: Reason) -> Row:
        return Row(listing=listing, membership=membership, reason=reason)

    if listing.state != "active":
        return rejected(listing.state)
    if membership is None:
        return rejected("unknown_membership")
    if not membership.included:
        return rejected("nonmember")
    if min(h.listings) > days[0]:
        return rejected("new_listing")
    if days[-1] not in h.quotes:
        return rejected("missing_quote")
    if any(d not in h.quotes for d in days):
        return rejected("history_gap")
    q = [h.quotes[d] for d in days]
    if q[-1].volume == 0:
        return rejected("zero_volume")
    liquidity = median(x.close * x.volume for x in q[-20:])
    if rules.order_usd > liquidity * rules.participation_bp / 10000:
        return Row(
            listing=listing,
            membership=membership,
            reason="illiquid",
            median_usd=liquidity,
        )
    returns = [(b.close * b.split + b.dividend) / a.close - 1 for a, b in pairwise(q)]
    facts = tuple(
        f
        for name in sorted(h.facts)
        if (f := latest(h.facts[name], days[-1])) is not None
    )
    return Row(
        listing=listing,
        membership=membership,
        reason="eligible",
        median_usd=liquidity,
        return_252=prod(1 + r for r in returns) - 1 if len(returns) >= 252 else None,
        volatility_63=stdev(returns[-63:]) if len(returns) >= 63 else None,
        facts=facts,
    )


def screen(
    tape: Tape, session: date, rules: Rules, *, at: datetime | None = None
) -> Screen:
    as_of = tape.observe(session, at=at)
    trade_on = advance(session, 1)
    days = window(session, rules.min_closes)
    rows = []
    symbols = set()
    for sid, h in sorted(tape.history.items()):
        listing = latest(h.listings, trade_on)
        if listing is None:
            member = latest(h.membership, trade_on)
            if member and member.included:
                raise ValueError(f"{sid}: member without a listing record.")
            continue
        if listing.state in ("active", "halted"):
            if listing.symbol in symbols:
                raise ValueError(f"Ambiguous active symbol {listing.symbol}.")
            symbols.add(listing.symbol)
        rows.append(_screen(h, listing, trade_on, days, rules))
    return Screen(session=session, as_of=as_of, trade_on=trade_on, rows=tuple(rows))
