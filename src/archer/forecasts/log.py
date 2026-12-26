"""Append-only record of forecasts and outcomes. Rows are independent by session.

A missed day leaves a visible gap and never blocks the next one. Any number of arms
and versions can run side by side. Nothing here places a trade.
"""

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from ..journal import load_object
from ..sessions import advance, market_hours
from ..strategy import Identifier, _Contract

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
# variance: mean daily variance over the sessions after as_of, overnight gaps included.
# return: log total return from the next open to the last close. A price jump before
# that open could not have been captured, so it earns no credit.
# rank: any number, where only the order matters. The outcome is the return from the
# next open to the last close, minus SPY over the same time.
# peers: that same return minus the average of the other stocks that trade similar
# amounts.
# similar: that same return minus what other stocks earned that are alike in industry,
# trading group, trend, last month, risk and usual trading.
Target = Literal["variance", "return", "rank", "peers", "similar"]


class Question(_Contract):
    """What is being predicted. Arms answering the same question can be compared."""

    asset: Identifier
    target: Target
    horizon: int = Field(ge=1, le=252)
    as_of: date

    @property
    def last_session(self) -> date:
        return advance(self.as_of, self.horizon)


class Forecast(_Contract):
    question: Question
    arm: Key
    version: Identifier
    status: Literal["ok", "abstain", "failed"]
    value: float | None = None
    reason: Identifier | None = None
    # The latest inputs as they looked that day, since vendors revise history, and
    # references to any documents used.
    features: dict[str, float] = Field(default_factory=dict)
    evidence: tuple[Identifier, ...] = ()
    code_sha256: Identifier
    cost_usd: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def complete(self) -> Self:
        if (self.status == "ok") != (self.value is not None):
            raise ValueError("Only a successful forecast has a value.")
        if (self.status == "ok") == (self.reason is not None):
            raise ValueError("Explain every abstention or failure, and nothing else.")
        if self.value is not None and self.question.target == "variance":
            if self.value <= 0:
                raise ValueError("Variance must be positive.")
        return self


class Outcome(_Contract):
    question: Question
    value: float


class Recorded[T](_Contract):
    at: AwareDatetime
    body: T


class ForecastLog:
    """One writer. Each row stores the digest of the row before it.

    The chain exposes edits and deletions inside the file. It cannot prove when a row
    was written, so keep an independent copy with its own timestamps.
    """

    def __init__(
        self, path: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = path
        self.clock = clock
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS rows (seq INTEGER PRIMARY KEY, "
                "kind TEXT NOT NULL, key TEXT NOT NULL, final INTEGER NOT NULL, "
                "raw TEXT NOT NULL, digest TEXT NOT NULL)"
            )
            # Failures may be retried before the deadline. Answers are final.
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS one_answer ON rows(kind, key) "
                "WHERE final = 1"
            )

    def add_forecasts(self, forecasts: Iterable[Forecast]) -> None:
        """Record all or none, inside the window between two sessions."""
        batch = [Forecast.model_validate(f) for f in forecasts]

        def check(now: datetime) -> None:
            for f in batch:
                closed = market_hours(f.question.as_of)[1]
                opens = market_hours(advance(f.question.as_of, 1))[0]
                if not closed <= now < opens:
                    raise ValueError(
                        "Forecasts must be recorded after the close "
                        "and before the next open."
                    )

        self._append("forecast", batch, check)

    def add_outcomes(self, outcomes: Iterable[Outcome]) -> None:
        batch = [Outcome.model_validate(o) for o in outcomes]

        def check(now: datetime) -> None:
            for o in batch:
                if now < market_hours(o.question.last_session)[1]:
                    raise ValueError("The outcome is not known yet.")

        self._append("outcome", batch, check)

    def _append(
        self,
        kind: str,
        batch: list[Forecast] | list[Outcome],
        check: Callable[[datetime], None],
    ) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Read the clock after taking the lock, just before writing.
            now = self.clock()
            check(now)
            last = db.execute(
                "SELECT digest FROM rows ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            previous = last[0] if last else ""
            for item in batch:
                raw = Recorded(at=now.astimezone(UTC), body=item).model_dump_json()
                digest = _digest(previous, raw)
                final = not isinstance(item, Forecast) or item.status != "failed"
                try:
                    db.execute(
                        "INSERT INTO rows(kind,key,final,raw,digest) VALUES(?,?,?,?,?)",
                        (kind, _key(item), final, raw, digest),
                    )
                except sqlite3.IntegrityError as exc:
                    raise ValueError(f"Already answered: {_key(item)}") from exc
                previous = digest

    def read(self) -> tuple[list[Recorded[Forecast]], list[Recorded[Outcome]]]:
        """Return verified rows. Refuse a file that was edited."""
        forecasts: list[Recorded[Forecast]] = []
        outcomes: list[Recorded[Outcome]] = []
        previous = ""
        with closing(sqlite3.connect(self.path)) as db:
            found = db.execute(
                "SELECT seq,kind,key,raw,digest FROM rows ORDER BY seq"
            ).fetchall()
        for i, (seq, kind, key, raw, digest) in enumerate(found, start=1):
            if seq != i or _digest(previous, raw) != digest:
                raise ValueError(f"Damaged forecast log at row {i}.")
            previous = digest
            load_object(raw)
            if kind == "forecast":
                forecasts.append(Recorded[Forecast].model_validate_json(raw))
                item: Forecast | Outcome = forecasts[-1].body
            else:
                outcomes.append(Recorded[Outcome].model_validate_json(raw))
                item = outcomes[-1].body
            if _key(item) != key:
                raise ValueError(f"Damaged forecast log at row {i}.")
        return forecasts, outcomes


def _digest(previous: str, raw: str) -> str:
    return hashlib.sha256((previous + raw).encode()).hexdigest()


def _key(item: Forecast | Outcome) -> str:
    q = item.question
    parts = [q.asset, q.target, q.horizon, str(q.as_of)]
    if isinstance(item, Forecast):
        parts += [item.arm, item.version]
    return json.dumps(parts)
