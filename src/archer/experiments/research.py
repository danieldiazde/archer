"""Synthetic, budgeted selection of research hypotheses. Values in basis points."""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from math import hypot, sqrt
from pathlib import Path
from random import Random
from statistics import NormalDist, mean, stdev
from typing import Literal

from pydantic import Field

from ..strategy import _Contract
from .study import Key


class BenchmarkPlan(_Contract):
    experiment: Key
    seed: int = Field(ge=0)
    trials_per_world: int = Field(ge=2)
    budget: int = Field(ge=2, le=12)
    family: Literal["synthetic_research_v1"] = "synthetic_research_v1"


WORLDS = ("null", "persistent", "fee_trap", "shift")
COST_BP = 10
FAMILY_NOISE = 10
INDIVIDUAL_NOISE = 15


@dataclass(frozen=True)
class Candidate:
    key: str
    family: int
    turnover: float


@dataclass(frozen=True)
class Observation:
    key: str
    net_bp: float


@dataclass(frozen=True)
class View:
    """The entire input to a scheduler. No world name, seed or grader state."""

    candidates: tuple[Candidate, ...]
    tested: tuple[Observation, ...]
    archive: tuple[Observation, ...]
    remaining: int

    @property
    def available(self) -> tuple[Candidate, ...]:
        tested = {o.key for o in self.tested}
        return tuple(c for c in self.candidates if c.key not in tested)


@dataclass(frozen=True)
class Scheduler:
    choose: Callable[[View], str | None]
    archive: Literal["none", "prior", "sham"] = "none"
    confirm: bool = True
    threshold_bp: float = 0.0


def _random_order(v: View) -> str:
    # The evaluator supplies the same freshly shuffled order to every scheduler.
    return v.available[0].key


def _ranked(v: View) -> str:
    prior = {o.key: o.net_bp for o in v.archive}
    return max(v.available, key=lambda c: prior[c.key]).key


def _diverse(v: View) -> str:
    prior = {o.key: o.net_bp for o in v.archive}

    # Within each family try the most promising variant first. Visit every
    # family before revisiting one, breaking ties by archived net advantage.
    available = v.available

    def order(c: Candidate):
        return sum(x.family == c.family for x in available), prior.get(c.key, 0.0)

    return max(available, key=order).key


def _follow_up(v: View) -> str:
    """Probe siblings of the strongest positive finding, otherwise diversify."""
    leader = max(v.tested, key=lambda x: x.net_bp, default=None)
    if leader and leader.net_bp > 0:
        family = next(c.family for c in v.candidates if c.key == leader.key)
        siblings = [c for c in v.available if c.family == family]
        if siblings:
            prior = {o.key: o.net_bp for o in v.archive}
            return max(siblings, key=lambda c: prior[c.key]).key
    return _diverse(v)


POLICIES = {
    "keep": Scheduler(lambda v: None, confirm=False),
    "random": Scheduler(_random_order, confirm=False),
    "random_confirm": Scheduler(_random_order),
    "sham": Scheduler(_ranked, archive="sham"),
    "memory": Scheduler(_ranked, archive="prior"),
    "diverse": Scheduler(_diverse),
    "follow_up": Scheduler(_follow_up, archive="prior"),
    "diverse_memory": Scheduler(_diverse, archive="prior"),
    # A single independent confirmation of one locked choice under the known
    # synthetic Gaussian noise model. This cutoff does not apply to market data.
    "strict_memory": Scheduler(
        _ranked,
        archive="prior",
        threshold_bp=NormalDist().inv_cdf(0.95) * hypot(FAMILY_NOISE, INDIVIDUAL_NOISE),
    ),
}


@dataclass(frozen=True)
class Episode:
    """Evaluator only. Each table is keyed by candidate, independent of query order."""

    candidates: tuple[Candidate, ...]
    archive: dict[str, float]
    sham: dict[str, float]
    development: dict[str, float]
    confirm: dict[str, float]
    holdout: dict[str, float]
    gross: dict[str, float]
    truth: dict[str, float]


def generate(world: str, seed: int) -> Episode:
    if world not in WORLDS:
        raise ValueError("Unknown synthetic world.")
    layout = Random(f"{seed}:layout")
    old, new = layout.sample(range(4), 2)
    rows = [(f, t) for f in range(4) for t in (0.25, 1.0, 3.0)]
    layout.shuffle(rows)
    candidates = tuple(Candidate(f"h{i:02}", f, t) for i, (f, t) in enumerate(rows))

    def edge(c: Candidate, past: bool) -> float:
        if world == "null":
            return 0.0
        if world == "fee_trap" and c.turnover == 3:
            return 29.0
        active = new if world == "shift" and not past else old
        if c.family != active:
            return 0.0
        return {0.25: 12.0, 1.0: 26.0, 3.0: 38.0}[c.turnover]

    def sample(stage: str) -> dict[str, float]:
        rng = Random(f"{seed}:{stage}")
        shocks = [rng.gauss(0, FAMILY_NOISE) for _ in range(4)]
        return {
            c.key: edge(c, stage == "archive")
            - COST_BP * c.turnover
            + shocks[c.family]
            + rng.gauss(0, INDIVIDUAL_NOISE)
            for c in candidates
        }

    archive = sample("archive")
    shuffled = list(archive.values())
    Random(f"{seed}:shuffle").shuffle(shuffled)
    gross = {c.key: edge(c, False) for c in candidates}
    truth = {c.key: gross[c.key] - COST_BP * c.turnover for c in candidates}
    return Episode(
        candidates,
        archive,
        dict(zip(archive, shuffled, strict=True)),
        sample("development"),
        sample("confirm"),
        sample("holdout"),
        gross,
        truth,
    )


@dataclass(frozen=True)
class Decision:
    tests: tuple[Observation, ...]
    confirmation: Observation | None
    choice: str | None


def play(episode: Episode, policy: Scheduler, budget: int) -> Decision:
    """Spend at most one credit per probe. Only the locked nominee can be confirmed."""
    if type(budget) is not int or not 2 <= budget <= len(episode.candidates):
        raise ValueError("Invalid research budget.")
    prior = {"prior": episode.archive, "sham": episode.sham, "none": {}}[policy.archive]
    archive = tuple(Observation(k, v) for k, v in prior.items())
    tests = []
    for remaining in range(budget - int(policy.confirm), 0, -1):
        view = View(episode.candidates, tuple(tests), archive, remaining)
        key = policy.choose(view)
        if key is None:
            break
        if key not in {c.key for c in view.available}:
            raise ValueError("Requested an unavailable experiment.")
        tests.append(Observation(key, episode.development[key]))
    best = max(tests, key=lambda o: o.net_bp, default=None)
    choice = best.key if best and best.net_bp > 0 else None
    confirmation = None
    if policy.confirm and choice is not None:
        confirmation = Observation(choice, episode.confirm[choice])
        if confirmation.net_bp <= policy.threshold_bp:
            choice = None
    return Decision(tuple(tests), confirmation, choice)


def grade(episode: Episode, choice: str | None) -> dict:
    """The unchanged reference has known zero excess return."""
    value = episode.truth[choice] if choice is not None else 0.0
    return dict(
        regret_bp=max(0.0, max(episode.truth.values())) - value,
        true_bp=value,
        holdout_bp=episode.holdout[choice] if choice is not None else 0.0,
        bad_change=choice is not None and value <= 0,
        kept=choice is None,
    )


def _summarize(scores: dict[str, list[dict]]) -> dict:
    baseline = scores["random_confirm"]
    summary = {}
    for name, results in scores.items():
        delta = [
            r["regret_bp"] - b["regret_bp"]
            for r, b in zip(results, baseline, strict=True)
        ]
        summary[name] = dict(
            regret_bp=mean(r["regret_bp"] for r in results),
            paired_delta_bp=mean(delta),
            paired_se_bp=stdev(delta) / sqrt(len(delta)),
            bad_change_pct=100 * mean(r["bad_change"] for r in results),
            keep_pct=100 * mean(r["kept"] for r in results),
            holdout_bp=mean(r["holdout_bp"] for r in results),
            mean_spent=mean(r["spent"] for r in results),
        )
    return summary


def benchmark(plan: BenchmarkPlan, output: Path) -> dict:
    """Freeze all decisions in each paired trial before grading any of them."""
    worlds = {}
    with (
        (output / "choices.jsonl").open("x", encoding="utf8") as choices,
        (output / "grades.jsonl").open("x", encoding="utf8") as grades,
    ):
        for world in WORLDS:
            scores = {name: [] for name in POLICIES}
            for trial in range(plan.trials_per_world):
                seed = Random(f"{plan.seed}:{world}:{trial}").getrandbits(128)
                episode = generate(world, seed)
                decisions = {
                    name: play(episode, policy, plan.budget)
                    for name, policy in POLICIES.items()
                }
                key = dict(world=world, trial=trial)
                choices.write(
                    json.dumps(
                        dict(
                            **key,
                            candidates=[asdict(c) for c in episode.candidates],
                            archive=episode.archive,
                            sham=episode.sham,
                            decisions={
                                name: asdict(d) for name, d in decisions.items()
                            },
                        )
                    )
                    + "\n"
                )
                results = {}
                for name, d in decisions.items():
                    results[name] = dict(
                        **grade(episode, d.choice),
                        spent=len(d.tests) + int(d.confirmation is not None),
                    )
                    scores[name].append(results[name])
                grades.write(
                    json.dumps(dict(**key, truth=episode.truth, results=results)) + "\n"
                )
            worlds[world] = _summarize(scores)
    return dict(
        evidence="synthetic_only",
        reference="random_confirm",
        trials_per_world=plan.trials_per_world,
        worlds=worlds,
    )
