"""Single-writer paper books. Lock at the close, mark through the following close.

Fractional, ideal target-weight fills at the next open. No broker connection.
Use unadjusted prices with explicit corporate actions. One file per book.
"""

from datetime import date
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from .journal import load_object
from .risk import RiskReview
from .sessions import advance
from .strategy import Identifier, WeightBP, _Contract


class Position(_Contract):
    session: date
    close: float = Field(gt=0)
    shares: float = Field(ge=0)
    cash: float = Field(ge=0)

    @property
    def nav(self) -> float:
        return self.shares * self.close + self.cash

    @property
    def weight_bp(self) -> int:
        return round(10000 * self.shares * self.close / self.nav)

    @model_validator(mode="after")
    def solvent(self) -> Self:
        if not 0 < self.nav < float("inf"):
            raise ValueError("Invalid book value.")
        return self


class Book(_Contract):
    name: Identifier
    asset: Identifier
    initial: Position
    cost_bp: float = Field(ge=0, lt=10000)
    cap_bp: WeightBP

    @model_validator(mode="after")
    def valid_session(self) -> Self:
        advance(self.initial.session, 0)
        return self


class Bar(_Contract):
    asset: Identifier
    session: date
    open: float = Field(gt=0)
    close: float = Field(gt=0)
    split: float = Field(default=1, gt=0)
    dividend_per_old_share: float = Field(default=0, ge=0)
    cash_return_bp: float = Field(default=0, gt=-10000)


class Fill(_Contract):
    before: Position
    market: Bar
    target_bp: WeightBP | None
    traded_value: float
    fee: float = Field(ge=0)
    after: Position

    @property
    def return_bp(self) -> float:
        return 10000 * (self.after.nav / self.before.nav - 1)


class Blocked(_Contract):
    """Unavailable signal. Still mark held assets and enforce the cap."""

    snapshot_id: Identifier
    asset: Identifier
    as_of: date
    reason: Literal["invalid_forecast", "missing_signal", "provider_failure"]
    raw_variance: float | None = None


class Order(_Contract):
    decision: RiskReview | Blocked

    @property
    def snapshot_id(self) -> str:
        if isinstance(self.decision, Blocked):
            return self.decision.snapshot_id
        return self.decision.snapshot.snapshot_id

    @property
    def target(self) -> int | None:
        if isinstance(self.decision, Blocked) or not self.decision.actionable:
            return None
        return self.decision.final_weight_bp

    def verify(self, book: Book, position: Position) -> None:
        if isinstance(self.decision, Blocked):
            if (
                self.decision.asset != book.asset
                or self.decision.as_of != position.session
            ):
                raise ValueError("Blocked decision belongs to another session.")
            return
        snapshot = self.decision.snapshot
        if (
            snapshot.as_of,
            snapshot.asset,
            snapshot.current_weight_bp,
            self.decision.cap_bp,
        ) != (position.session, book.asset, position.weight_bp, book.cap_bp):
            raise ValueError(
                "Decision does not match marked holdings, asset, date or cap."
            )


def _fill(book: Book, position: Position, order: Order, bar: Bar) -> Fill:
    if bar.asset != book.asset or bar.session != advance(position.session, 1):
        raise ValueError("Expected the next session for this asset.")
    # Corporate actions accrue only to the pre-existing holdings.
    stock = position.shares * bar.split * bar.open
    cash = (
        position.cash * (1 + bar.cash_return_bp / 10000)
        + position.shares * bar.dividend_per_old_share
    )
    nav = stock + cash
    # Abstention preserves the shares except for a binding risk limit.
    if order.target is None and stock <= nav * (book.cap_bp / 10000):
        # No rebalancing or fractional dust trades during an outage.
        return Fill(
            before=position,
            market=bar,
            target_bp=None,
            traded_value=0,
            fee=0,
            after=Position(
                session=bar.session,
                close=bar.close,
                shares=position.shares * bar.split,
                cash=cash,
            ),
        )
    weight = (order.target if order.target is not None else book.cap_bp) / 10000
    # Solve stock + trade = weight * (nav - cost * abs(trade)).
    gap = weight * nav - stock
    rate = book.cost_bp / 10000
    trade = gap / (1 + weight * rate if gap >= 0 else 1 - weight * rate)
    fee = abs(trade) * rate
    after = Position(
        session=bar.session,
        close=bar.close,
        shares=weight * (nav - fee) / bar.open,
        cash=(1 - weight) * (nav - fee),
    )
    return Fill(
        before=position,
        market=bar,
        target_bp=order.target,
        traded_value=trade,
        fee=fee,
        after=after,
    )


class Ledger:
    """Verify every transition from a trusted opening book at startup.

    Rerunning the latest lock or settlement has no economic effect.
    """

    def __init__(self, path: Path, book: Book) -> None:
        self.path = path
        self.book = Book.model_validate(book)
        self.position = self.book.initial

        self.pending: Order | None = None
        self.last: Fill | None = None
        self._ids: set[str] = set()
        if not path.exists():
            with path.open("x", encoding="utf8") as f:
                f.write(self.book.model_dump_json() + "\n")
            return
        with path.open(encoding="utf8") as stream:
            for n, line in enumerate(stream):
                if not line.endswith("\n"):
                    raise ValueError("Incomplete ledger entry.")
                load_object(line)
                if n == 0:
                    if Book.model_validate_json(line) != self.book:
                        raise ValueError("Opening book mismatch.")
                elif self.pending is None:
                    self._lock(Order.model_validate_json(line), replay=True)
                else:
                    fill = Fill.model_validate_json(line)
                    if (
                        _fill(self.book, self.position, self.pending, fill.market)
                        != fill
                    ):
                        raise ValueError("Ledger reconciliation failed.")
                    self._apply(fill)
            if stream.tell() == 0:
                raise ValueError("Empty ledger.")

    def _write(self, event: _Contract) -> None:
        with self.path.open("a", encoding="utf8") as f:
            f.write(event.model_dump_json() + "\n")

    def lock(self, decision: RiskReview | Blocked) -> None:
        order = Order(decision=decision)
        if self.pending == order:
            return
        self._lock(order, replay=False)

    def _lock(self, order: Order, *, replay: bool) -> None:
        key = order.snapshot_id
        if self.pending or key in self._ids:
            raise ValueError("Conflicting or reused decision.")
        order.verify(self.book, self.position)
        if not replay:
            self._write(order)
        self.pending = order
        self._ids.add(key)

    def _apply(self, fill: Fill) -> None:
        self.position = fill.after
        self.last = fill
        self.pending = None

    def settle(self, market: Bar) -> Fill:
        bar = Bar.model_validate(market)
        if self.last and bar == self.last.market:
            return self.last
        if self.pending is None:
            raise ValueError("Missing locked decision or conflicting settlement.")
        fill = _fill(self.book, self.position, self.pending, bar)
        self._write(fill)
        self._apply(fill)
        return fill
