"""Single-asset decisions. The remainder stays in cash. No execution here."""

from datetime import date
from json import JSONDecodeError
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter

from .journal import load_object

WeightBP = Annotated[int, Field(ge=0, le=10_000)]
Identifier = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
Evidence = Literal[
    "current_weight_bp",
    "forecast_daily_variance",
    "return_21",
    "return_252",
    "fixed_weight_bp",
]


class _Contract(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        revalidate_instances="always",
    )


class Snapshot(_Contract):
    """The runner supplies an immutable view of one completed session."""

    snapshot_id: Identifier
    as_of: date
    asset: Identifier
    current_weight_bp: WeightBP
    # The historical loss floor must never be a tradable variance estimate.
    forecast_daily_variance: float | None = Field(default=None, gt=1e-12)
    return_21: float | None = Field(default=None, gt=-1)
    return_252: float | None = Field(default=None, gt=-1)
    fixed_weight_bp: WeightBP | None = None


class Target(_Contract):
    """Absolute portfolio weight in basis points, before applying risk limits."""

    kind: Literal["target"]
    snapshot_id: Identifier
    target_weight_bp: WeightBP
    evidence: tuple[Evidence, ...] = Field(min_length=1)


class Abstain(_Contract):
    """No allocation recommendation. A target of zero explicitly exits."""

    kind: Literal["abstain"]
    snapshot_id: Identifier


Decision = Annotated[Target | Abstain, Field(discriminator="kind")]
_DECISION = TypeAdapter(Decision)


class Policy[View, Choice](Protocol):
    """All strategies consume a frozen observation and produce a typed proposal."""

    def decide(self, snapshot: View) -> Choice: ...


class Strategy(Policy[Snapshot, Decision], Protocol):
    """Single-asset specialization."""


def parse_decision(raw: str | bytes) -> Decision:
    """Parse external JSON without guessing what a malformed reply meant."""
    try:
        load_object(raw)
    except JSONDecodeError:
        # Keep the existing Pydantic validation error for malformed JSON.
        pass
    return _DECISION.validate_json(raw, strict=True)


def evaluate(strategy: Strategy, snapshot: Snapshot) -> Decision:
    """Enforce the same contract for every policy, including Python implementations."""
    return validate_decision(strategy.decide(snapshot), snapshot)


def validate_decision(proposal: Decision, snapshot: Snapshot) -> Decision:
    """Check both first proposals and revisions against the original snapshot."""
    decision = _DECISION.validate_python(proposal, strict=True)
    if decision.snapshot_id != snapshot.snapshot_id:
        raise ValueError("Decision refers to a different snapshot.")
    if isinstance(decision, Target):
        for field in decision.evidence:
            if getattr(snapshot, field) is None:
                raise ValueError(f"Decision cites absent input: {field}")
    return decision


class HoldCurrent:
    """Reference policy that proposes the current weight on every snapshot."""

    def decide(self, snapshot: Snapshot) -> Target:
        return Target(
            kind="target",
            snapshot_id=snapshot.snapshot_id,
            target_weight_bp=snapshot.current_weight_bp,
            evidence=("current_weight_bp",),
        )
