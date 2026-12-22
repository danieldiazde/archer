"""Deterministic reference allocations. Remainders go to largest fractional parts."""

from math import floor, fsum

from .portfolio import Allocation, PortfolioSnapshot, Weight


def _allocate(
    s: PortfolioSnapshot, scores: list[float], budget: int = 10000
) -> Allocation:
    total = fsum(scores)
    scaled = [budget * (x / total) for x in scores]
    units = [floor(x) for x in scaled]
    order = sorted(
        range(len(scores)), key=lambda i: (units[i] - scaled[i], s.assets[i].asset)
    )
    for i in order[: budget - sum(units)]:
        units[i] += 1
    return Allocation(
        snapshot_id=s.snapshot_id,
        weights=tuple(
            Weight(asset=v.asset, bp=w) for v, w in zip(s.assets, units, strict=True)
        ),
    )


class EqualWeight:
    def __init__(self, budget_bp: int = 10000) -> None:
        if type(budget_bp) is not int or not 0 <= budget_bp <= 10000:
            raise ValueError("Invalid allocation budget.")
        self.budget_bp = budget_bp

    def decide(self, snapshot: PortfolioSnapshot) -> Allocation:
        return _allocate(snapshot, [1.0] * len(snapshot.assets), self.budget_bp)


class TopTwo:
    def decide(self, snapshot: PortfolioSnapshot) -> Allocation:
        ranks = []
        for view in snapshot.assets:
            if view.return_252 is None:
                raise ValueError("Missing 252-session return.")
            ranks.append((-view.return_252, view.asset))
        chosen = {name for _, name in sorted(ranks)[:2]}
        return _allocate(snapshot, [float(v.asset in chosen) for v in snapshot.assets])


class InverseVolatility:
    def decide(self, snapshot: PortfolioSnapshot) -> Allocation:
        scores = []
        for view in snapshot.assets:
            if view.volatility_63 is None or view.volatility_63 <= 0:
                raise ValueError("Need positive 63-session volatility.")
            scores.append(1 / view.volatility_63)
        return _allocate(snapshot, scores)


class TrendToCash:
    """Leave each nonpositive 252-session position in cash without redistributing it."""

    def decide(self, snapshot: PortfolioSnapshot) -> Allocation:
        base = EqualWeight().decide(snapshot)
        weights = []
        for slot, view in zip(base.weights, snapshot.assets, strict=True):
            if view.return_252 is None:
                raise ValueError("Missing 252-session return.")
            weights.append(
                slot if view.return_252 > 0 else Weight(asset=slot.asset, bp=0)
            )
        return Allocation(snapshot_id=snapshot.snapshot_id, weights=tuple(weights))
