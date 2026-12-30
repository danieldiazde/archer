"""Ask an idea the cheap questions before anyone builds a test for it.

The rules are explained in docs/ideas.md. This file never looks at a result, so
checking an idea does not count as an attempt.
"""

from datetime import date
from math import ceil, sqrt
from statistics import NormalDist
from typing import Annotated, Literal

from pydantic import Field

from ..events.bench import (
    ATTEMPTS,
    HOLDINGS,
    STRETCHES_LEAST,
    VISIBLE,
    Plan,
    lucky_chance,
)
from ..events.earnings import SMALL_EDGE_BP, TIERS
from ..events.form import ITEMS_SINCE
from ..records import Contract, Identifier

# Published effects are about half as large in later years and after publication.
KEPT = 0.5
# A sign that has to pay alone needs a test that shows it 80% of the time. For a place
# in the team less is enough, because the team is tested again. At 40%, more real signs
# than lucky ones get a place even if only one idea in ten is real (docs/ideas.md).
TEAM_CHANCE = 0.40
# The share of the visible effect that shows that often.
TEAM_SHARE = (NormalDist().inv_cdf(0.975) + NormalDist().inv_cdf(TEAM_CHANCE)) / VISIBLE
# The smallest team. Three signs that have nothing in common earn √3 times as much as
# one, and pay the costs once (docs/decisions/0022-team.md).
TEAM_LEAST = 3
# How much one case differs from the next, by sessions held: the middle of our finished
# studies. Single events jump more than the many stocks of a ranking.
EVENTS_BP = {5: 950.0, 21: 1800.0, 63: 3100.0}
RANKING_BP = {5: 740.0, 21: 1100.0, 63: 2300.0}
# Stocks move together, so cases of the same weeks share this part of their variance.
# Fitted once to the finished studies. A test holds it against them.
SHARED = 0.04
# The largest plausible effect that nobody has measured, before costs.
UNMEASURED_BP = {5: 75.0, 21: 150.0, 63: 250.0}
# Worth collecting on paper if enough unseen cases come within this many years.
LOG_YEARS = 3
LONGEST = 30
# With fewer separate stretches, worthless ideas pass more often than they should.
FEW_STRETCHES = 15
# No finished study had a spread below about 0.6 of the usual one.
SPREAD_LEAST = 0.6
YEAR = 252
COST_BP = {name: cost for name, _, cost in TIERS}

Year = Annotated[int, Field(ge=1900, le=2100)]
# US stocks trade in cents since April 2001. Our costs would be wrong before that.
TestYear = Annotated[int, Field(ge=2002, le=2100)]
Basis = Annotated[float, Field(gt=0)]
# Why the price is slow. Signs of a team have to differ in this, so that they do not
# all stop working at once.
Reason = Literal["unread", "unjoined", "forced", "crowd", "risk"]


class Card(Contract):
    """One idea, with everything that can be known before a test."""

    name: Identifier
    claim: Identifier  # one sentence that a test can prove wrong
    why: Identifier  # why the price does not show it yet
    reason: Reason  # the same in one word, see docs/ideas.md
    against: Identifier  # the best evidence or argument against it
    new_information: bool
    kind: Literal["ranking", "buy", "avoid"]
    horizon: Literal[5, 21, 63]
    group: Literal["large", "middle", "small"]  # the costliest one it trades
    cases_a_year: Basis
    cases_from: Identifier  # who counted them
    # The kinds of SEC filings that are the sign, such as "8-K 4.02". The catalogue of
    # cases then replaces the number above.
    filings: Annotated[list[Identifier], Field(min_length=1)] | None = None
    test_from: TestYear
    test_to: TestYear
    # Where someone looked for a measured effect, and what they found.
    searched: Identifier
    # Before costs. For a ranking the best minus the worst, else one side alone. All
    # three are empty if nobody has measured it.
    effect_bp: Basis | None
    effect_sessions: Annotated[int, Field(gt=0)] | None  # how long it took
    effect_from: Identifier | None
    # The years that raised the idea or measured it, and any that are remembered.
    seen_from: Year | None
    seen_to: Year | None
    other_stocks: Identifier | None  # which stocks, if none of them was seen
    spread_bp: Basis | None = None
    spread_from: Identifier | None = None
    closest: Identifier | None  # the most similar finished or planned study
    difference: Identifier  # what it adds to that one, or why none is close
    data: Identifier  # where the data is
    dollars: Annotated[float, Field(ge=0)]  # what the data and the AI would cost


def counted(card: Card, catalogue: dict, today: date) -> Card:
    """The card with the number of cases that a test could use, from the catalogue.

    Filings of two kinds often come together, and then they are one case. So a case is
    left out if another kind of the same sign came shortly before it. In no year and
    group is the number higher than the true one, and often it is lower.
    """
    if card.filings is None:
        return card
    kinds, listed = set(card.filings), catalogue["kinds"]
    if rare := sorted(kinds - listed.keys()):
        said = f"The catalogue does not list {', '.join(rare)}: misspelled, too rare or not collected"
        # A number has to be above zero. This one is too small for any test.
        return card.model_copy(update={"cases_a_year": 0.01, "cases_from": said})
    names = [name for name, _, _ in TIERS]
    groups = names[: names.index(card.group) + 1]
    # The current year is not over, so its number would be too small.
    full = [y for y in catalogue["years"] if y < catalogue["through"][:4]]
    # Only years that a test may use. If none is left, the latest ones say what to expect.
    unseen = [y for y in full if int(y) in unseen_years(card, today)] or full[-3:]
    items = any(kind.startswith("8-K ") for kind in kinds)
    candidates = usable = 0
    for kind in kinds:
        line = listed[kind]
        others = [table for x, table in line["interrupted"].items() if x in kinds]
        for year in unseen:
            # Together with an item of event reports, a sign starts late in 2004.
            if items and not kind.startswith("8-K ") and int(year) <= ITEMS_SINCE.year:
                continue
            at = catalogue["years"].index(year)
            for group in groups:
                lost = sum(table[group][at] for table in others if group in table)
                candidates += max(0, line["candidates"][group][at] - lost)
                usable += max(0, line["usable"][str(card.horizon)][group][at] - lost)
    said = (
        f"The catalogue has {usable / len(unseen):,.0f} usable cases a year of "
        f"{candidates / len(unseen):,.0f} candidates, {unseen[0]} to {unseen[-1]}. "
        f"The card said {card.cases_a_year:,g}"
    )
    update = {
        "cases_a_year": usable / len(unseen) or 0.01,
        "cases_from": said,
        # A test cannot start before the catalogue does.
        "test_from": max(card.test_from, int(catalogue["years"][0])),
    }
    return card.model_copy(update=update)


def unseen_years(card: Card, today: date) -> set[int]:
    """The years of the test that nobody has used to find or measure the effect."""
    years = set(range(card.test_from, min(card.test_to, today.year) + 1))
    if card.seen_from is not None and card.seen_to is not None:
        if card.other_stocks is None:
            years -= set(range(card.seen_from, card.seen_to + 1))
    return years


def fresh_years(card: Card, today: date) -> float:
    """How many unseen years there are. The running one counts as far as it has come."""
    running = today.timetuple().tm_yday / 366
    years = unseen_years(card, today)
    return sum(running if year == today.year else 1.0 for year in years)


def visible_bp(card: Card, years: float) -> float:
    """The smallest effect that this many years would show 80% of the time.

    `bench.smallest_visible` treats every case as independent. This one adds what
    cases of the same weeks share, which more cases cannot average away.
    """
    if years <= 0:
        return float("inf")
    own = 1 / (card.cases_a_year * years)
    if card.kind == "ranking":
        # Only the best and the worst part are held against each other.
        own *= 2 / Plan("ranking").part
    shared = SHARED * card.horizon / (YEAR * years)
    return VISIBLE * (card.spread_bp or usual_spread(card)) * sqrt(own + shared)


def usual_spread(card: Card) -> float:
    return (RANKING_BP if card.kind == "ranking" else EVENTS_BP)[card.horizon]


def before_costs_bp(card: Card) -> float:
    """What is probably left of the effect. An effect that nobody has measured counts
    as the largest plausible one."""
    if card.effect_bp is None or card.effect_sessions is None:
        return UNMEASURED_BP[card.horizon]
    # A position that ends sooner gets only its share of a slow effect.
    return KEPT * min(1.0, card.horizon / card.effect_sessions) * card.effect_bp


def left_bp(card: Card) -> float:
    """The same after costs, for a sign that is traded alone."""
    return before_costs_bp(card) - costs_bp(card)


def costs_bp(card: Card) -> float:
    # A ranking pays on both sides. Staying away from a stock costs nothing.
    trades = {"ranking": 2, "buy": 1, "avoid": 0}[card.kind]
    return trades * COST_BP[card.group]


def chance(target: float, visible: float) -> float:
    """How often the test would show an effect of this size, if it is real."""
    return NormalDist().cdf(VISIBLE * target / visible - NormalDist().inv_cdf(0.975))


def stretches(card: Card, years: float) -> float:
    """How many separate periods the common test can draw from."""
    return years * YEAR / (HOLDINGS * card.horizon)


def enough(card: Card, years: float, target: float, share: float = 1.0) -> bool:
    """Whether a common test of that many unseen years could show the effect. `share`
    is the part of the clearly visible effect that is asked for."""
    return (
        target >= SMALL_EDGE_BP
        and card.cases_a_year * years >= Plan(card.kind).least
        and stretches(card, years) >= STRETCHES_LEAST
        and share * visible_bp(card, years) <= target
    )


def pays(card: Card, years: float) -> bool:
    """Whether a test could show that the sign earns something after its own costs."""
    return enough(card, years, left_bp(card))


def knows(card: Card, years: float) -> bool:
    """Whether a test could show that the sign knows something, before any cost."""
    # An unmeasured effect is a guess at its upper end, so nothing is given away there.
    share = 1.0 if card.effect_bp is None else TEAM_SHARE
    return enough(card, years, before_costs_bp(card), share)


def check(card: Card, studies: frozenset[str], today: date) -> dict:
    """Say `go`, `team`, `log` or `stop`, and why. `studies` are those that we know.

    `team` means that the sign cannot pay alone, but that a test could show whether it
    knows something. `log` means that only unseen cases are missing, and that a free
    nightly log on paper would collect them soon enough.
    """
    years = fresh_years(card, today)
    alone, before = left_bp(card), before_costs_bp(card)
    visible = visible_bp(card, years)
    reasons = _faults(card, studies, today, before)
    if reasons:
        verdict = "stop"
    elif pays(card, years):
        verdict = "go"
    elif knows(card, years):
        verdict, reasons = "team", _shortfalls(card, years, alone, "after costs")
    else:
        later = (years + more for more in range(1, LONGEST + 1))
        waits = (n for n, y in enumerate(later, 1) if pays(card, y) or knows(card, y))
        wait = next(waits, None)
        verdict = "log" if wait is not None and wait <= LOG_YEARS else "stop"
        reasons = _shortfalls(card, years, before, "before costs")
        reasons.append(
            f"Even {LONGEST} more years would not bring enough unseen cases."
            if wait is None
            else f"Enough unseen cases in about {_years(wait)} from now."
        )
    measured = card.effect_bp is not None
    return {
        "name": card.name,
        "verdict": verdict,
        "reason": card.reason,
        "reasons": reasons,
        "warnings": _warnings(card, years),
        "new_information": card.new_information,
        "unseen_years": round(years, 1),
        "unseen_cases": round(card.cases_a_year * years),
        "visible_bp": round(visible, 1) if years else None,
        "before_costs_bp": round(before, 1) if measured else None,
        "chance_to_know": round(chance(before, visible), 2) if years else 0.0,
        "after_costs_bp": round(alone, 1) if measured else None,
        "chance_to_pay": round(chance(alone, visible), 2) if years else 0.0,
    }


def _faults(
    card: Card, studies: frozenset[str], today: date, before: float
) -> list[str]:
    """What waiting would not repair."""
    reasons = []
    if card.test_to < card.test_from:
        reasons.append("The test ends before it starts.")
    if card.test_to > today.year:
        reasons.append("The test counts years that have not happened yet.")
    seen = (card.seen_from, card.seen_to)
    effect = (card.effect_bp, card.effect_sessions, card.effect_from)
    if None in effect and any(part is not None for part in effect):
        reasons.append("An effect needs its size, its sessions and its source.")
    elif card.effect_bp is not None and None in seen:
        reasons.append("The years behind the measured effect are missing.")
    if card.seen_from is not None and card.seen_to is not None:
        if card.seen_to < card.seen_from:
            reasons.append("The seen years end before they start.")
    elif seen != (None, None):
        reasons.append("Only one end of the seen years is given.")
    if (card.spread_bp is None) != (card.spread_from is None):
        reasons.append("A spread needs its source, and a source its spread.")
    elif card.spread_bp is not None:
        if card.spread_bp < SPREAD_LEAST * usual_spread(card):
            reasons.append("The spread is smaller than in any of our studies.")
    if card.closest is not None and card.closest not in studies:
        reasons.append(f"There is no study called {card.closest}.")
    if card.dollars > 0:
        reasons.append(f"It costs ${card.dollars:,.2f}. The owner decides on money.")
    if before < SMALL_EDGE_BP:
        reasons.append(
            f"Half of the effect is {_percent(before)} before costs. "
            f"Below {_percent(SMALL_EDGE_BP)} it is not worth having."
        )
    if (together := sqrt(TEAM_LEAST) * before) <= (costs := costs_bp(card)):
        reasons.append(
            f"Three such signs together would earn {_percent(together)} at best, and "
            f"their trades cost {_percent(costs)}."
        )
    return reasons


def _shortfalls(card: Card, years: float, target: float, when: str) -> list[str]:
    """Why a test cannot show an effect of this size, before or after costs."""
    if not years:
        return ["Every year of the test was already seen."]
    if target < SMALL_EDGE_BP:
        return [f"Alone it would leave {_percent(target)} {when}."]
    reasons, least = [], Plan(card.kind).least
    if (cases := card.cases_a_year * years) < least:
        reasons.append(f"Only {cases:,.0f} unseen cases. A test needs {least}.")
    if stretches(card, years) < STRETCHES_LEAST:
        needed = ceil(STRETCHES_LEAST * HOLDINGS * card.horizon / YEAR)
        reasons.append(f"Only {_years(years)} unseen. A test needs {needed}.")
    if (visible := visible_bp(card, years)) > target:
        reasons.append(
            f"The test clearly sees an effect from {_percent(visible)}. "
            + (
                f"Nobody has measured it, and more than {_percent(target)} {when} "
                "is rare."
                if card.effect_bp is None
                else f"{_percent(target)} is expected {when}."
            )
        )
    return reasons


def _warnings(card: Card, years: float) -> list[str]:
    """What a reader has to know, whatever the answer is."""
    warnings = []
    if card.effect_bp is None:
        warnings.append(
            f"Nobody has measured this, so {_percent(before_costs_bp(card))} before "
            "costs was assumed. "
            "If a page gives a number for it or for something close, that one decides."
        )
    if STRETCHES_LEAST <= stretches(card, years) < FEW_STRETCHES:
        warnings.append(
            f"Only {stretches(card, years):.0f} separate periods. Worthless ideas then "
            "pass up to three times as often as they should."
        )
    return warnings


def _years(count: float) -> str:
    text = f"{count:.1f}".removesuffix(".0")
    return {"0": "a few days", "1": "1 year"}.get(text, f"{text} years")


def _percent(bp: float) -> str:
    return f"{bp / 100:.2f}%"


def in_order(answers: list[dict]) -> list[dict]:
    """Go, team, log, stop. Within each, new information first, then measured effects,
    then the clearest test. The chance of an unmeasured one rests on an assumption."""
    return sorted(
        answers,
        key=lambda a: (
            ("go", "team", "log", "stop").index(a["verdict"]),
            not a["new_information"],
            a["before_costs_bp"] is None,
            -a["chance_to_pay" if a["verdict"] == "go" else "chance_to_know"],
        ),
    )


def describe(answers: list[dict]) -> str:
    lines = []
    for answer in in_order(answers):
        lines.append(f"{answer['verdict'].upper()}  {answer['name']}")
        if answer["visible_bp"] is not None:
            lines.append(
                f"    {answer['unseen_cases']:,} unseen cases in "
                f"{_years(answer['unseen_years'])}. Clearly visible from "
                f"{_percent(answer['visible_bp'])}. Reason: {answer['reason']}."
            )
            for question, size, seen in (
                ("Does it know something, before costs?", "before_costs", "know"),
                ("Does it pay alone, after costs?", "after_costs", "pay"),
            ):
                expected = answer[f"{size}_bp"]
                hope = "unmeasured" if expected is None else _percent(expected)
                lines.append(
                    f"    {question} Expected: {hope}. If that is real, the test shows "
                    f"it in {answer[f'chance_to_{seen}']:.0%} of cases."
                )
        lines += [f"    {reason}" for reason in answer["reasons"]]
        lines += [f"    Careful: {warning}" for warning in answer["warnings"]]
    lines.append(
        f"{ATTEMPTS} studies are registered. With one more, the chance that luck alone "
        f"has passed at least one is {lucky_chance(ATTEMPTS + 1):.0%}."
    )
    return "\n".join(lines)
