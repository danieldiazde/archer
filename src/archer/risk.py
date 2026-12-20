"""One optional reconsideration, then an unconditional single-asset cap."""

from collections.abc import Callable
from pathlib import Path
from typing import Literal, Self

from pydantic import TypeAdapter, model_validator

from .journal import load_object
from .strategy import Decision, Snapshot, Target, WeightBP, _Contract, validate_decision

_WEIGHT = TypeAdapter(WeightBP)


def cap_weight(target_bp: int, cap_bp: int) -> int:
    """Project a validated long-only target onto the permitted allocation."""
    return min(
        _WEIGHT.validate_python(target_bp, strict=True),
        _WEIGHT.validate_python(cap_bp, strict=True),
    )


class Feedback(_Contract):
    rule: Literal["maximum_weight"] = "maximum_weight"
    cap_bp: WeightBP


Reconsider = Callable[[Snapshot, Target, Feedback], Decision]
Failure = Literal["invalid_revision", "timeout", "provider_error"]


def _weight(snapshot: Snapshot, proposal: Decision | None) -> int:
    # No new instruction means preserve current exposure, subject to the cap.
    return (
        proposal.target_weight_bp
        if isinstance(proposal, Target)
        else snapshot.current_weight_bp
    )


class RiskReview(_Contract):
    """A single paper decision. No order placement or implicit agent memory."""

    snapshot: Snapshot
    cap_bp: WeightBP
    original: Decision
    feedback: Feedback | None
    revision: Decision | None
    error: Failure | None
    direct_cap_bp: WeightBP
    final_weight_bp: WeightBP

    @model_validator(mode="after")
    def check_record(self) -> Self:
        original = validate_decision(self.original, self.snapshot)
        selected: Decision | None = original
        if self.feedback is not None:
            if (
                self.feedback.cap_bp != self.cap_bp
                or not isinstance(original, Target)
                or original.target_weight_bp <= self.cap_bp
            ):
                raise ValueError("Feedback requires a matching cap violation.")
            if (self.revision is None) == (self.error is None):
                raise ValueError("Expected exactly one revision or failure.")
            selected = self.revision
            if selected is not None:
                validate_decision(selected, self.snapshot)
        elif self.revision is not None or self.error is not None:
            raise ValueError("Unexpected response without feedback.")
        if self.direct_cap_bp != cap_weight(
            _weight(self.snapshot, original), self.cap_bp
        ):
            raise ValueError("Inconsistent direct cap result.")
        if self.final_weight_bp != cap_weight(
            _weight(self.snapshot, selected), self.cap_bp
        ):
            raise ValueError("Inconsistent final allocation.")
        return self

    @property
    def actionable(self) -> bool:
        active = self.revision if self.feedback else self.original
        return self.error is None and isinstance(active, Target)

    def append_to(self, path: Path) -> None:
        """Append one JSON line to a local, single-writer experiment log."""
        with path.open("a", encoding="utf-8") as stream:
            stream.write(self.model_dump_json() + "\n")

    @classmethod
    def replay(cls, line: str) -> Self:
        """Recheck the recorded decision and cap without calling an agent."""
        load_object(line)
        return cls.model_validate_json(line)


def review(
    snapshot: Snapshot,
    original: Decision,
    *,
    cap_bp: int,
    reconsider: Reconsider | None = None,
) -> RiskReview:
    """Omit reconsider for the direct-cap control. The adapter owns its timeout."""
    cap_bp = _WEIGHT.validate_python(cap_bp, strict=True)
    original = validate_decision(original, snapshot)
    feedback = None
    revision = None
    error: Failure | None = None
    if (
        reconsider is not None
        and isinstance(original, Target)
        and original.target_weight_bp > cap_bp
    ):
        feedback = Feedback(cap_bp=cap_bp)
        try:
            revision = validate_decision(
                reconsider(snapshot, original, feedback), snapshot
            )
        except TimeoutError:
            error = "timeout"
        except ValueError:
            error = "invalid_revision"
        except (RuntimeError, OSError):
            error = "provider_error"

    selected = original if feedback is None else revision
    return RiskReview(
        snapshot=snapshot,
        cap_bp=cap_bp,
        original=original,
        feedback=feedback,
        revision=revision,
        error=error,
        direct_cap_bp=cap_weight(_weight(snapshot, original), cap_bp),
        final_weight_bp=cap_weight(_weight(snapshot, selected), cap_bp),
    )
