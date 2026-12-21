"""Simple single-asset controls. All decisions use completed sessions only."""

from .strategy import Decision, Snapshot, Target


class FixedWeight:
    def decide(self, snapshot: Snapshot) -> Target:
        if snapshot.fixed_weight_bp is None:
            raise ValueError("Missing fixed weight.")
        return Target(
            kind="target",
            snapshot_id=snapshot.snapshot_id,
            target_weight_bp=snapshot.fixed_weight_bp,
            evidence=("fixed_weight_bp",),
        )


class Trend:
    """Invest after a positive trailing year, otherwise exit."""

    def decide(self, snapshot: Snapshot) -> Decision:
        if snapshot.return_252 is None:
            raise ValueError("Trend requires 252 completed returns.")
        return Target(
            kind="target",
            snapshot_id=snapshot.snapshot_id,
            target_weight_bp=10000 if snapshot.return_252 > 0 else 0,
            evidence=("return_252",),
        )


class Reversal:
    """Invest after a negative trailing month, otherwise exit."""

    def decide(self, snapshot: Snapshot) -> Decision:
        if snapshot.return_21 is None:
            raise ValueError("Reversal requires 21 completed returns.")
        return Target(
            kind="target",
            snapshot_id=snapshot.snapshot_id,
            target_weight_bp=10000 if snapshot.return_21 < 0 else 0,
            evidence=("return_21",),
        )
