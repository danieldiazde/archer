"""Security-level evidence. Security IDs persist across ticker changes."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, Field, TypeAdapter, model_validator

from ..journal import load_object
from ..ledger import Bar
from ..sessions import advance, market_hours
from ..strategy import Identifier, _Contract

NY = ZoneInfo("America/New_York")


def cutoff(session: date) -> datetime:
    """The close observation window ends at 18:00 New York time."""
    advance(session, 0)
    return datetime.combine(session, time(18), NY)


class Evidence(_Contract):
    sid: Identifier
    effective: date
    available_at: AwareDatetime
    source: Identifier


class Listing(Evidence):
    kind: Literal["listing"] = "listing"
    symbol: str = Field(pattern=r"^[A-Z][A-Z0-9.-]{0,19}$")
    state: Literal["active", "halted", "bankrupt", "acquired", "delisted"]
    cash_per_share: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def settlement(self) -> Self:
        if self.cash_per_share is not None and self.state in ("active", "halted"):
            raise ValueError("Only terminal events can settle positions.")
        return self


class Membership(Evidence):
    kind: Literal["member"] = "member"
    included: bool


class Fundamental(Evidence):
    """Effective is the fiscal period end. Use distinct metrics for units and periods."""

    kind: Literal["fact"] = "fact"
    metric: Identifier
    value: float | None


class Quote(Evidence):
    kind: Literal["quote"] = "quote"
    open: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)
    split: float = Field(default=1, gt=0)
    dividend: float = Field(default=0, ge=0)

    def bar(self) -> Bar:
        return Bar(
            asset=self.sid,
            session=self.effective,
            open=self.open,
            close=self.close,
            split=self.split,
            dividend_per_old_share=self.dividend,
        )


Event = Listing | Membership | Fundamental | Quote
_RECORD = TypeAdapter(Annotated[Event, Field(discriminator="kind")])


def read_events(path: Path) -> Iterator[Event]:
    with path.open(encoding="utf8") as stream:
        for n, line in enumerate(stream, 1):
            try:
                load_object(line)
                yield _RECORD.validate_json(line)
            except ValueError as exc:
                raise ValueError(f"Invalid evidence on line {n}: {exc}") from exc


@dataclass
class History:
    listings: dict[date, Listing] = field(default_factory=dict)
    membership: dict[date, Membership] = field(default_factory=dict)
    facts: dict[str, dict[date, Fundamental]] = field(default_factory=dict)
    quotes: dict[date, Quote] = field(default_factory=dict)

    def add(self, e: Event) -> None:
        if isinstance(e, Listing):
            self.listings[e.effective] = e
        elif isinstance(e, Membership):
            self.membership[e.effective] = e
        elif isinstance(e, Fundamental):
            self.facts.setdefault(e.metric, {})[e.effective] = e
        else:
            self.quotes[e.effective] = e


def latest[T](versions: dict[date, T], through: date) -> T | None:
    key = max((d for d in versions if d <= through), default=None)
    return versions[key] if key else None


class Tape:
    """Advance in knowledge time. Revisions replace only their own effective key."""

    def __init__(self, records: Iterable[Event]):
        unique: dict[tuple[str, str, date, datetime, str], Event] = {}
        valid_dates: set[date] = set()
        for record in records:
            e = _RECORD.validate_python(record)
            if not isinstance(e, Fundamental) and e.effective not in valid_dates:
                advance(e.effective, 0)
                valid_dates.add(e.effective)
            if (
                isinstance(e, (Quote, Fundamental))
                and e.available_at.astimezone(NY).date() < e.effective
            ):
                raise ValueError("An observation cannot predate its period.")
            if isinstance(e, Quote) and e.available_at < market_hours(e.effective)[1]:
                raise ValueError("Daily prices cannot be known before the close.")
            key = (
                e.sid,
                e.kind,
                e.effective,
                e.available_at,
                e.metric if isinstance(e, Fundamental) else "",
            )
            if unique.setdefault(key, e) != e:
                raise ValueError(f"Conflicting versions for {e.sid} on {e.effective}.")
        if not unique:
            raise ValueError("No evidence.")
        self._events = iter(sorted(unique.values(), key=lambda x: x.available_at))
        self._next = next(self._events, None)
        self._through: datetime | None = None
        self.history: dict[str, History] = {}

    def observe(self, session: date, *, at: datetime | None = None) -> datetime:
        end = cutoff(session) if at is None else at
        if (
            end.utcoffset() is None
            or not market_hours(session)[1]
            <= end
            < market_hours(advance(session, 1))[0]
        ):
            raise ValueError(
                "Observation must fall between this close and the next open."
            )
        if self._through and self._through > end:
            raise ValueError("Cannot rewind a tape. Open another reader.")
        while self._next is not None and self._next.available_at <= end:
            event = self._next
            if event.sid not in self.history:
                self.history[event.sid] = History()
            self.history[event.sid].add(event)
            self._next = next(self._events, None)
        self._through = end
        return end
