"""Classify vendor changes to bars that a paper series has already recorded."""

import hashlib
import json
from collections.abc import Sequence
from datetime import date
from statistics import median
from typing import Literal

from .ledger import Bar
from .strategy import Identifier, _Contract

# Relative to the recorded close. Below NOISE a change is float representation.
NOISE = 1e-6
LIMIT_BP = 10


class Revision(_Contract):
    asset: Identifier
    session: date
    field: Literal["open", "close", "dividend_per_old_share"]
    was: float
    now: float


class ReviewRequired(ValueError):
    """The owner must inspect these exact changes before the series continues."""

    def __init__(self, revisions: Sequence[Revision], token: str) -> None:
        self.token = token
        lines = [
            f"  {r.asset} {r.session} {r.field}: {r.was:g} -> {r.now:g}"
            for r in revisions
        ]
        super().__init__(
            "\n".join(
                [
                    "Market revision needs review. Nothing was recorded.",
                    *lines,
                    f"After checking a second source, rerun with --accept {token}",
                ]
            )
        )


def _token(revisions: Sequence[Revision]) -> str:
    raw = json.dumps([r.model_dump(mode="json") for r in revisions], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def reconcile(
    recorded: Sequence[Sequence[Bar]],
    observed: Sequence[Sequence[Bar]],
    accept: str | None = None,
) -> tuple[tuple[Revision, ...], str | None]:
    """Return changes to log and the token used, if any. Never alters a recorded bar."""

    def identity(panel: Sequence[Sequence[Bar]]) -> list:
        return [
            [(b.asset, b.session, b.split, b.cash_return_bp) for b in row]
            for row in panel
        ]

    if identity(recorded) != identity(observed):
        raise ValueError("Session, membership, split or cash rate changed.")
    for old, new in zip(
        zip(*recorded, strict=True), zip(*observed, strict=True), strict=True
    ):
        # A split rescales the vendor's history but not the shares in our books.
        shift = median(b.close / a.close for a, b in zip(old, new, strict=True)) - 1
        if abs(shift) > LIMIT_BP / 10000:
            raise ValueError(
                f"{old[0].asset} history was rescaled, possibly by a split. "
                "Recorded shares cannot be reused. Start a separate series."
            )
    revisions = []
    review = False
    for before, after in zip(recorded, observed, strict=True):
        for a, b in zip(before, after, strict=True):
            for field in ("open", "close", "dividend_per_old_share"):
                was, now = getattr(a, field), getattr(b, field)
                gap = abs(now - was) / a.close
                if gap <= NOISE:
                    continue
                revisions.append(
                    Revision(
                        asset=a.asset, session=a.session, field=field, was=was, now=now
                    )
                )
                # A distribution changes cash owed, whatever its size.
                if field == "dividend_per_old_share" or gap > LIMIT_BP / 10000:
                    review = True
    if not review:
        return tuple(revisions), None
    token = _token(revisions)
    if accept != token:
        raise ReviewRequired(revisions, token)
    return tuple(revisions), token
