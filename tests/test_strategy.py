"""One static snapshot, interchangeable strategies, no API calls."""

import json
from datetime import date

import pytest
from pydantic import ValidationError

from archer.strategy import (
    Abstain,
    Decision,
    HoldCurrent,
    Snapshot,
    Strategy,
    Target,
    evaluate,
    parse_decision,
)

SNAPSHOT = Snapshot(
    snapshot_id="case-1",
    as_of=date(2026, 12, 18),
    asset="SPY",
    current_weight_bp=3000,
    forecast_daily_variance=0.0002,
)
REPLY = {
    "kind": "target",
    "snapshot_id": "case-1",
    "target_weight_bp": 7000,
    "evidence": ["forecast_daily_variance"],
}


class RecordedAgent:
    """A test double that exercises the JSON boundary with a fixed reply."""

    def __init__(self, reply: dict[str, object]) -> None:
        self.reply = reply

    def decide(self, snapshot: Snapshot) -> Decision:
        return parse_decision(json.dumps(self.reply))


def test_same_runner_accepts_a_rule_and_a_recorded_agent() -> None:
    strategies: list[Strategy] = [HoldCurrent(), RecordedAgent(REPLY)]
    proposals = [evaluate(policy, SNAPSHOT) for policy in strategies]
    assert [p.target_weight_bp for p in proposals if isinstance(p, Target)] == [
        3000,
        7000,
    ]
    assert SNAPSHOT.current_weight_bp == 3000


def test_zero_exposure_is_different_from_abstaining() -> None:
    exit_decision = evaluate(RecordedAgent(dict(REPLY, target_weight_bp=0)), SNAPSHOT)
    abstain = evaluate(
        RecordedAgent({"kind": "abstain", "snapshot_id": "case-1"}), SNAPSHOT
    )
    assert isinstance(exit_decision, Target) and exit_decision.target_weight_bp == 0
    assert isinstance(abstain, Abstain)
    assert not hasattr(abstain, "target_weight_bp")


@pytest.mark.parametrize("bad", ["7000", True, 0.7, -1, 10001, None])
def test_invalid_weight_cannot_be_silently_coerced(bad: object) -> None:
    with pytest.raises(ValidationError):
        evaluate(RecordedAgent(dict(REPLY, target_weight_bp=bad)), SNAPSHOT)


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "abstain"},
        {"kind": "buy"},
        {"evidence": []},
        {"evidence": ["tomorrows_price"]},
        {"asset": "OTHER"},
        {"bypass_risk": True},
    ],
)
def test_rejects_contradictions_and_unknown_fields(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        evaluate(RecordedAgent({**REPLY, **overrides}), SNAPSHOT)


def test_stale_snapshot_rejected_even_for_a_typed_strategy() -> None:
    class Stale:
        def decide(self, snapshot: Snapshot) -> Decision:
            return Abstain(kind="abstain", snapshot_id="yesterday")

    with pytest.raises(ValueError, match="snapshot"):
        evaluate(Stale(), SNAPSHOT)


def test_snapshot_is_immutable() -> None:
    with pytest.raises(ValidationError):
        setattr(SNAPSHOT, "current_weight_bp", 0)


def test_invalid_output_is_never_an_abstention() -> None:
    with pytest.raises(ValidationError):
        parse_decision("not JSON")


def test_duplicate_json() -> None:
    with pytest.raises(ValueError, match="Duplicate"):
        parse_decision(
            '{"kind":"target","snapshot_id":"s","target_weight_bp":9500,"target_weight_bp":100,"evidence":["current_weight_bp"]}'
        )


def test_no_floor_as_signal() -> None:
    with pytest.raises(ValueError):
        Snapshot(
            snapshot_id="x",
            as_of=SNAPSHOT.as_of,
            asset="X",
            current_weight_bp=0,
            forecast_daily_variance=1e-12,
        )
