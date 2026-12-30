import json
import sys
from datetime import date
from math import sqrt

import pytest
from pydantic import ValidationError

from archer.events import bench
from archer.ideas import __main__ as command
from archer.ideas.check import (
    EVENTS_BP,
    RANKING_BP,
    SHARED,
    TEAM_CHANCE,
    TEAM_SHARE,
    UNMEASURED_BP,
    Card,
    before_costs_bp,
    chance,
    check,
    counted,
    describe,
    fresh_years,
    in_order,
    left_bp,
    team_size,
    visible_bp,
)

KNOWN = frozenset({"late-filings"})
TODAY = date(2026, 12, 31)
RAW = {
    "name": "Silence",
    "claim": "Silent companies do worse for a month.",
    "why": "Nobody reads what is missing.",
    "reason": "unread",
    "against": "Some price vendors sell this.",
    "new_information": True,
    "kind": "avoid",
    "horizon": 21,
    "group": "middle",
    "cases_a_year": 1000,
    "cases_from": "Counted in the briefing.",
    "test_from": 2016,
    "test_to": 2025,
    "searched": "Three searches. One paper measured it.",
    "effect_bp": 300.0,
    "effect_sessions": 21,
    "effect_from": "https://example.org/paper",
    "seen_from": 1995,
    "seen_to": 2015,
    "other_stocks": None,
    "closest": None,
    "difference": "No study of ours looked at silence.",
    "data": "https://example.org/data",
    "dollars": 0,
}


def card(**changes) -> Card:
    return Card.model_validate(RAW | changes)


def unmeasured(**changes) -> Card:
    names = ("effect_bp", "effect_sessions", "effect_from", "seen_from", "seen_to")
    return card(**(dict.fromkeys(names) | changes))


def answer(one: Card, today: date = TODAY) -> dict:
    return check(one, KNOWN, today)


def fresh(one: Card, today: date = TODAY) -> float:
    return fresh_years(one, today)


def test_a_good_idea_may_go_and_its_numbers_can_be_checked_by_hand():
    # Ten unseen years with 1,000 cases each. Half of 3% is left, for free.
    # 2.8 x 18% x sqrt(1/10,000 + 0.04 x 21 / 2,520) = 1.0492%.
    assert answer(card()) == {
        "name": "Silence",
        "verdict": "go",
        "reason": "unread",
        "reasons": [],
        "warnings": [],
        "new_information": True,
        "unseen_years": 10,
        "unseen_cases": 10_000,
        "visible_bp": 104.9,
        # Staying away from a stock costs nothing, so both questions are one.
        "before_costs_bp": 150.0,
        "chance_to_know": 0.98,
        "after_costs_bp": 150.0,
        "chance_to_pay": 0.98,
        "team_size": None,
    }


# World news through foreign sales, as it was known before its test: 9,240 cases a
# year, a gap of 0.80% a month, costs of 0.55%, and most of twelve unseen years.
WORLD = {
    "kind": "ranking",
    "group": "small",
    "cost_bp": 55.0,
    "cost_from": "The plan of the study.",
    "cases_a_year": 9240.0,
    "effect_bp": 80.0,
    "seen_from": 1990,
    "seen_to": 2014,
    "test_from": 2015,
    "test_to": 2026,
}


def test_a_ranking_that_cannot_pay_alone_may_still_be_tested_for_the_team():
    # Half of 0.80% is left, and its trades cost 0.55%.
    # 2.8 x 11% x sqrt(10/110,880 + 0.04 x 21 / 3,024) = 0.5909%.
    got = answer(card(**WORLD))
    assert (got["verdict"], got["visible_bp"]) == ("team", 59.1)
    assert (got["before_costs_bp"], got["after_costs_bp"]) == (40.0, -15.0)
    assert (got["chance_to_know"], got["chance_to_pay"]) == (0.47, 0.0)
    # Four signs earn twice as much as one: 0.80% - 0.55% = 0.25%.
    assert got["team_size"] == 4
    assert got["reasons"] == [
        "Alone it would leave -0.15% after costs.",
        "4 such signs together would leave 0.25% or more after costs, if they have "
        "nothing in common.",
    ]
    # Without 2015, whose first quarter was seen, it needs one more year.
    late = answer(card(**WORLD | {"seen_to": 2015}))
    assert (late["verdict"], late["chance_to_know"]) == ("log", 0.44)
    assert late["reasons"][-1] == (
        "In about 1 year a test could show that it knows something."
    )
    # A named cost is never taken in silence.
    assert got["warnings"] == [
        "Its costs of 0.55% are its own number: The plan of the study."
    ]
    # A sign that can pay alone is asked that, also if it could join a team.
    best = answer(card(**WORLD | {"effect_bp": 240.0}))
    assert (best["verdict"], best["team_size"]) == ("go", 1)


def test_a_place_in_the_team_needs_a_test_that_shows_the_effect_in_45_of_100():
    visible = visible_bp(card(**WORLD), 12)
    assert chance(TEAM_SHARE * visible, visible) == pytest.approx(0.45)
    edge = 2 * TEAM_SHARE * visible
    good, bad = (answer(card(**WORLD | {"effect_bp": edge * x})) for x in (1.01, 0.99))
    assert good["verdict"] == "team"
    # One more year is enough for the other one.
    assert bad["verdict"] == "log"
    assert "is expected before costs" in bad["reasons"][0]
    # Alone, 80% is asked for, as ever.
    alone = visible + 55
    pay, not_quite = (
        answer(card(**WORLD | {"effect_bp": 2 * alone + x})) for x in (0.1, -0.1)
    )
    assert (pay["verdict"], not_quite["verdict"]) == ("go", "team")
    assert "is expected after costs" in not_quite["reasons"][0]
    # Whoever tests it now should know what one more year would bring.
    assert not_quite["reasons"][-1] == (
        "In about 1 year a test could also show that it pays alone."
    )
    assert "also show" not in str(answer(card(**WORLD))["reasons"])
    # Five more years are too far away to wait for.
    far = 2 * (visible_bp(card(**WORLD), 16.5) + 55)
    assert "also show" not in str(answer(card(**WORLD | {"effect_bp": far}))["reasons"])
    # A large effect whose years are all used gets both answers after the same wait.
    used = answer(card(**WORLD | {"seen_to": 2026, "effect_bp": 900.0}))
    assert (used["verdict"], used["reasons"][-2:]) == (
        "log",
        [
            "In about 2 years a test could show that it knows something.",
            "In about 2 years a test could also show that it pays alone.",
        ],
    )


def test_no_more_lucky_signs_than_real_ones_get_a_place():
    # One idea in ten is real. In invented markets 3 to 5 of 100 worthless signs look
    # like they know something.
    assert 0.1 * TEAM_CHANCE >= 0.9 * 0.05


def test_signs_that_would_need_too_large_a_team_stop():
    # Two trades in small stocks cost 1.20%. Five signs earn √5 times as much as one.
    one = {"kind": "ranking", "group": "small", "cases_a_year": 1e6, "test_from": 2006}
    one |= {"seen_to": 2005}
    edge = 2 * 145 / sqrt(5)
    assert team_size(card(**one, effect_bp=edge)) == 5
    assert answer(card(**one, effect_bp=edge * 1.001))["verdict"] == "team"
    short = answer(card(**one, effect_bp=edge * 0.999))
    assert short["verdict"] == "stop"
    assert short["reasons"] == [
        "It would take 6 such signs to leave 0.25% after their costs of 1.20%. More "
        "than 5 with nothing in common are not to be expected."
    ]


@pytest.mark.parametrize("kind", ["buy", "avoid"])
def test_signs_of_single_events_share_no_costs_and_get_no_place(kind):
    one = {"cases_a_year": 1200, "effect_bp": 180.0, "group": "large"}
    got = answer(card(**one, kind=kind))
    # A ranking may join with this chance. Single events have to pay alone.
    assert TEAM_CHANCE < got["chance_to_know"] < 0.8
    assert (got["verdict"], got["team_size"]) == ("stop", None)
    assert "is expected after costs" in got["reasons"][0]
    assert answer(card(**one, kind="ranking"))["verdict"] == "team"


def test_an_unmeasured_ranking_gets_no_discount_for_the_team():
    # A guess at the upper end has to be clearly visible. 1.50% before costs is, and
    # what is left of it after costs is not.
    one = unmeasured(kind="ranking", group="small", cases_a_year=1200)
    visible = visible_bp(one, 10)
    assert left_bp(one) < TEAM_SHARE * visible < visible < before_costs_bp(one)
    assert left_bp(one) == 30.0
    got = answer(one)
    assert got["verdict"] == "team"
    assert got["warnings"][0].startswith("Nobody has measured this, so 1.50% before")
    few = answer(one.model_copy(update={"test_from": 2023}))
    assert few["verdict"] == "log" and "more than 1.50% before costs" in str(few)


def test_a_short_history_gets_no_discount_for_the_team():
    # Fifteen separate periods of two months are two and a half years.
    one = WORLD | {"seen_to": 2014, "test_from": 2024}
    two, three = card(**one | {"test_from": 2025}), card(**one)
    for card_, years, verdict in ((two, 2, "log"), (three, 3, "team")):
        halfway = 2 * 0.8 * visible_bp(card_, years)
        same = card_.model_copy(update={"effect_bp": halfway})
        assert (same.effect_bp or 0) > 2 * TEAM_SHARE * visible_bp(card_, years)
        assert answer(same)["verdict"] == verdict
    # Fourteen and a half are not yet enough: two full years and five months.
    early, years = date(2027, 5, 31), 2 + 151 / 366
    one = card(**WORLD | {"test_from": 2025, "test_to": 2027, "seen_to": 2024})
    halfway = 2 * 0.8 * visible_bp(one, years)
    same = one.model_copy(update={"effect_bp": halfway})
    assert answer(same, early)["verdict"] == "log"


def test_a_ranking_of_few_stocks_shares_no_costs():
    """Its stocks would hardly ever meet those of another sign."""
    # A hundred stocks in each of the twelve holding periods of a year.
    enough = answer(card(**WORLD | {"cases_a_year": 1200, "effect_bp": 150.0}))
    fewer = answer(card(**WORLD | {"cases_a_year": 1199, "effect_bp": 150.0}))
    assert (enough["verdict"], fewer["verdict"]) == ("team", "stop")
    assert fewer["reasons"][0] == "Alone it would leave 0.20% after costs."
    # What pays alone needs nobody.
    alone = card(**WORLD | {"cases_a_year": 1199, "effect_bp": 900.0})
    assert answer(alone)["verdict"] == "go"


def test_a_sign_that_leaves_enough_is_no_team_of_one():
    got = answer(card(**WORLD | {"effect_bp": 162.0}))
    assert (got["verdict"], got["team_size"]) == ("team", 1)
    assert "together" not in str(got["reasons"])


def test_a_named_cost_replaces_that_of_the_group():
    one = card(kind="buy", group="small", cost_bp=20.0, cost_from="Counted")
    assert left_bp(one) == 130.0


def test_a_position_that_leaves_too_little_never_goes():
    # A test of so many cases sees 0.20%, but it is not worth having.
    one = {"kind": "ranking", "group": "large", "horizon": 5, "effect_sessions": 5}
    one = card(**one, effect_bp=80.0, cases_a_year=1e9)
    assert left_bp(one) == 20.0 > visible_bp(one, 10)
    assert answer(one)["verdict"] == "team"
    buy = answer(card(kind="buy", group="large", effect_bp=69.8, cases_a_year=1e9))
    assert buy["verdict"] == "stop"
    assert buy["reasons"] == [
        "It would leave 0.25% after costs. Below 0.25% it is not worth having."
    ]


# The table of our own past in the guide, with what was known before each test.
PAST = {"seen_from": 1990, "seen_to": 2014, "test_from": 2015, "test_to": 2025}


@pytest.mark.parametrize(
    ("one", "today", "verdict", "known"),
    [
        # Late reports, 63 sessions.
        (
            card(
                **PAST,
                horizon=63,
                cases_a_year=599 / 11,
                effect_bp=500.0,
                effect_sessions=63,
            ),
            TODAY,
            "stop",
            0.36,
        ),
        # Companies that stay silent.
        (
            card(**PAST | {"test_to": 2026}, cases_a_year=375, effect_bp=130.0),
            TODAY,
            "stop",
            0.36,
        ),
        # The AI reader after one season: the ranking over 21 sessions.
        (
            unmeasured(kind="ranking", cases_a_year=7708, test_from=2026, test_to=2026),
            date(2026, 4, 1),
            "log",
            0.17,
        ),
    ],
)
def test_the_guide_says_what_the_checker_answers_about_our_past(
    one, today, verdict, known
):
    got = answer(one, today)
    assert (got["verdict"], got["chance_to_know"]) == (verdict, known)


@pytest.mark.parametrize("reason", ["unread", "unjoined", "forced", "crowd", "risk"])
def test_every_reason_of_the_guide_is_known(reason):
    assert answer(card(reason=reason))["reason"] == reason


# What the finished studies really measured: kind, sessions held, cases, years, spread
# and the width of the 95% range, all from their published results.
FINISHED = [
    ("avoid", 63, 530, 11, 3142.8, 521.9),
    ("avoid", 63, 307, 11, 2180.8, 541.5),
    ("avoid", 21, 539, 11, 2014.8, 345.7),
    ("avoid", 5, 540, 11, 1091.9, 191.4),
    ("ranking", 63, 58_294, 10.9, 2313.6, 265.9),
    ("ranking", 21, 58_325, 10.9, 988.7, 77.8),
]


@pytest.mark.parametrize(("kind", "held", "cases", "years", "spread", "wide"), FINISHED)
def test_the_formula_agrees_with_what_finished_studies_measured(
    kind, held, cases, years, spread, wide
):
    one = card(kind=kind, horizon=held, cases_a_year=cases / years, spread_bp=spread)
    real = bench.VISIBLE * wide / (2 * 1.96)
    assert 0.75 < visible_bp(one, years) / real < 1.3


def test_a_later_study_saw_more_than_the_formula_expected():
    """Foreign sales, which the formula never saw. The guide names both numbers."""
    seen = []
    for held, cases, spread, wide in (
        (21, 90_054, 1117.6, 67.5),
        (63, 90_021, 2316.1, 126.9),
    ):
        one = card(
            kind="ranking", horizon=held, cases_a_year=cases / 11.4, spread_bp=spread
        )
        seen.append(visible_bp(one, 11.4) / (bench.VISIBLE * wide / (2 * 1.96)))
    assert seen == pytest.approx([1.3, 2.25], abs=0.05)


# The spreads of the main samples of all finished studies, by sessions held.
SPREADS = {
    "buy": {
        5: [595.8, 770.8, 949.0, 1018.6, 1091.9],
        21: [1032.5, 1106.0, 1770.5, 1847.7, 2014.8],
        63: [2057.3, 2180.8, 3142.8, 3265.1, 4258.2],
    },
    "ranking": {5: [738.1], 21: [988.7, 1246.2], 63: [2313.6]},
}


@pytest.mark.parametrize("held", [5, 21, 63])
def test_the_usual_spread_is_the_middle_of_our_studies(held):
    for kind, table in (("buy", EVENTS_BP), ("ranking", RANKING_BP)):
        found = sorted(SPREADS[kind][held])
        middle = (found[len(found) // 2] + found[(len(found) - 1) // 2]) / 2
        assert table[held] == pytest.approx(middle, rel=0.03)
        plain = card(kind=kind, horizon=held)
        named = card(kind=kind, horizon=held, spread_bp=table[held], spread_from="x")
        assert visible_bp(plain, 10) == visible_bp(named, 10)
    assert visible_bp(card(horizon=held), 10) == visible_bp(
        card(horizon=held, kind="buy"), 10
    )


def test_the_chance_to_see_an_effect():
    # 2.8 standard errors show in 80% of tests and 1.96 in half of them.
    assert chance(100, 100) == pytest.approx(0.80, abs=0.001)
    assert chance(1.96, 2.8) == pytest.approx(0.5, abs=0.001)
    assert chance(0, 100) == pytest.approx(0.025)
    used = answer(card(seen_to=2025, seen_from=2016))
    assert used["chance_to_know"] == used["chance_to_pay"] == 0.0


def test_more_cases_of_the_same_weeks_stop_helping():
    few, many = card(cases_a_year=1e3), card(cases_a_year=1e9)
    limit = bench.VISIBLE * EVENTS_BP[21] * sqrt(SHARED * 21 / 2520)
    assert visible_bp(many, 10) == pytest.approx(limit)
    assert visible_bp(few, 10) > visible_bp(many, 10) > visible_bp(many, 11)
    alone = bench.smallest_visible(10_000, EVENTS_BP[21], bench.Plan("avoid"))
    assert visible_bp(few, 10) > alone


def test_a_ranking_only_uses_its_best_and_worst_part():
    one = card(kind="ranking", cases_a_year=100)
    own = bench.smallest_visible(1000, RANKING_BP[21], bench.Plan("ranking"))
    shared = bench.VISIBLE * RANKING_BP[21] * sqrt(SHARED * 21 / 2520)
    assert visible_bp(one, 10) == pytest.approx(sqrt(own**2 + shared**2))


@pytest.mark.parametrize(
    ("kind", "group", "left"),
    [
        ("avoid", "small", 200.0),
        ("buy", "large", 190.0),
        ("buy", "small", 140.0),
        ("ranking", "middle", 150.0),
    ],
)
def test_half_of_the_effect_is_left_and_every_trade_is_paid(kind, group, left):
    assert left_bp(card(kind=kind, group=group, effect_bp=400.0)) == left


def test_a_shorter_position_gets_only_its_share_of_a_slow_effect():
    assert left_bp(card(horizon=5, effect_bp=420.0)) == pytest.approx(50.0)
    assert left_bp(card(horizon=63, effect_bp=420.0)) == 210.0


def test_an_unmeasured_effect_pays_its_costs_too():
    assert left_bp(unmeasured()) == 150.0
    assert left_bp(unmeasured(kind="buy", group="small")) == 90.0
    assert left_bp(unmeasured(kind="ranking", group="large")) == 130.0
    assert before_costs_bp(unmeasured(kind="ranking", group="small")) == 150.0
    small = {"kind": "ranking", "group": "small", "cases_a_year": 6000}
    got = answer(unmeasured(**small, horizon=5))
    assert (got["verdict"], got["chance_to_pay"]) == ("team", 0.0)
    assert got["reasons"][0] == "Alone it would leave -0.45% after costs."
    assert got["warnings"][0].startswith("Nobody has measured this, so 0.75% before")


def test_years_that_someone_saw_do_not_count():
    assert fresh(card(seen_from=2000, seen_to=2015)) == 10
    assert fresh(card(seen_from=2000, seen_to=2016)) == 9
    assert fresh(card(seen_from=2018, seen_to=2030)) == 2
    assert fresh(card(seen_from=2020, seen_to=2020)) == 9
    assert fresh(card(seen_to=2025, other_stocks="Those outside the study")) == 10
    assert fresh(unmeasured()) == 10
    assert fresh(unmeasured(seen_from=2024, seen_to=2025)) == 8


def test_the_running_year_counts_as_far_as_it_has_come():
    january, one = date(2027, 1, 3), card(test_from=2026, test_to=2027)
    assert fresh(one, january) == pytest.approx(1 + 3 / 366)
    assert fresh(card(test_from=2026, test_to=2026), january) == 1
    new = card(test_from=2027, test_to=2027)
    assert (
        answer(new, january)["reasons"][1] == "Only a few days unseen. A test needs 2."
    )
    assert "    8 unseen cases in a few days." in describe([answer(new, january)])
    assert fresh(one, date(2026, 7, 1)) == pytest.approx(182 / 366)


def test_a_lead_from_all_our_years_has_to_wait_for_new_cases():
    got = answer(card(seen_from=2016, seen_to=2025, effect_bp=900.0))
    assert (got["verdict"], got["unseen_years"]) == ("log", 0)
    assert got["visible_bp"] is None
    # Eight stretches of two months need 336 sessions, so more than one year.
    assert got["reasons"] == [
        "Every year of the test was already seen.",
        "In about 2 years a test could show that it pays.",
    ]


def test_an_idea_is_only_logged_if_the_answer_comes_within_three_years():
    one = {"cases_a_year": 100, "effect_bp": 560.0}
    needed = next(y for y in range(1, 31) if visible_bp(card(**one), y) <= 280)
    assert needed == 5
    assert answer(card(**one, test_from=2024))["verdict"] == "log"
    assert answer(card(**one, test_from=2025))["verdict"] == "stop"
    assert answer(card(**one, test_from=2021))["verdict"] == "go"


def test_too_few_cases_and_too_few_years_are_named():
    few = answer(card(cases_a_year=9.9, effect_bp=5000.0))
    assert few["verdict"] == "log"
    assert few["reasons"][0] == "Only 99 unseen cases. A test needs 100."
    assert answer(card(cases_a_year=10, effect_bp=5000.0))["verdict"] == "go"
    # Eight stretches of six months are 1,008 sessions: exactly four years.
    held = {"horizon": 63, "effect_bp": 5000.0}
    assert answer(card(**held, test_from=2022))["verdict"] == "go"
    short = answer(card(**held, test_from=2023))
    assert short["reasons"][0] == "Only 3 years unseen. A test needs 4."
    assert short["reasons"][1] == "In about 1 year a test could show that it pays."


def test_a_short_history_comes_with_a_warning():
    # Fifteen stretches of six months are seven and a half years.
    held = {"horizon": 63, "effect_bp": 5000.0}
    assert answer(card(**held, test_from=2018))["warnings"] == []
    (warning,) = answer(card(**held, test_from=2019))["warnings"]
    assert warning.startswith("Only 14 separate periods.")


def test_an_effect_that_no_test_can_see_stops():
    got = answer(card(cases_a_year=10, effect_bp=60.0))
    assert got["verdict"] == "stop"
    assert got["reasons"][-1].startswith("Even 30 more years")


def test_an_effect_that_costs_eat_stops():
    got = answer(card(kind="buy", cases_a_year=1e6, effect_bp=49.8))
    assert got["verdict"] == "stop"
    assert got["reasons"][0].startswith("Half of the effect is 0.25% before costs.")
    # One trade costs 0.25%, so half of 1.00% leaves just enough to ask.
    for effect, stops in ((99.8, True), (100.0, False)):
        said = str(answer(card(kind="buy", effect_bp=effect))["reasons"])
        assert ("not worth" in said) == stops


@pytest.mark.parametrize("held", [5, 21, 63])
def test_an_idea_nobody_measured_needs_a_test_that_sees_a_plausible_size(held):
    # The spread at which ten years show exactly the largest plausible effect.
    one = {"horizon": held, "spread_from": "Counted"}
    edge = EVENTS_BP[held] * UNMEASURED_BP[held] / visible_bp(card(horizon=held), 10)
    good = answer(unmeasured(**one, spread_bp=edge * 0.999))
    assert (good["verdict"], good["after_costs_bp"]) == ("go", None)
    assert good["warnings"][0].startswith("Nobody has measured this")
    bad = answer(unmeasured(**one, spread_bp=edge * 1.001))
    assert bad["verdict"] == "log"
    assert "Nobody has measured it" in bad["reasons"][0]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"test_from": 2026, "test_to": 2025}, "ends before it starts"),
        ({"test_to": 2027}, "have not happened yet"),
        ({"effect_from": None}, "its size, its sessions and its source"),
        ({"effect_sessions": None}, "its size, its sessions and its source"),
        ({"effect_bp": None}, "its size, its sessions and its source"),
        ({"seen_from": None}, "years behind the measured effect"),
        ({"seen_to": None}, "Only one end"),
        ({"seen_from": 2016}, "seen years end before"),
        ({"spread_bp": 1700.0}, "needs its source"),
        ({"spread_from": "x"}, "needs its source"),
        ({"spread_bp": 1079.0, "spread_from": "x"}, "smaller than in any"),
        ({"cost_bp": 5.0}, "A cost needs its source"),
        ({"cost_from": "x"}, "A cost needs its source"),
        ({"kind": "buy", "cost_bp": 9.9, "cost_from": "x"}, "0.10%, for large"),
        ({"kind": "ranking", "cost_bp": 19.9, "cost_from": "x"}, "0.20%, for large"),
        ({"kind": "ranking", "cost_bp": 50.1, "cost_from": "x"}, "and 0.50%, for the"),
        ({"cost_bp": 1.0, "cost_from": "x"}, "The cost has to lie between"),
        ({"closest": "late-filing"}, "no study called late-filing"),
        ({"dollars": 0.01}, "The owner decides on money"),
    ],
)
def test_an_open_question_stops(changes, reason):
    got = answer(card(**changes))
    assert got["verdict"] == "stop"
    assert any(reason in line for line in got["reasons"])


def test_a_test_and_its_evidence_may_be_one_year_long():
    one = card(seen_from=2015, seen_to=2015, test_from=2025, test_to=2025)
    assert not any("start" in reason for reason in answer(one)["reasons"])


def test_a_known_study_and_a_sourced_spread_may_go():
    assert answer(card(closest="late-filings"))["verdict"] == "go"
    assert answer(card(spread_bp=1080.0, spread_from="x"))["verdict"] == "go"


@pytest.mark.parametrize(
    "changes",
    [
        {"why": " "},
        {"reason": "a good story"},
        {"reason": None},
        {"searched": ""},
        {"difference": None},
        {"horizon": 10},
        {"kind": "short"},
        {"cases_a_year": 0},
        {"effect_bp": -5.0},
        {"other_stocks": True},
        {"test_from": 2001},
        {"dollars": float("nan")},
        {"hunch": "extra"},
    ],
)
def test_a_card_with_a_wrong_field_is_refused(changes):
    with pytest.raises(ValidationError):
        card(**changes)


def test_the_order_is_answer_then_new_then_measured_then_the_clearest():
    line = {"new_information": True, "before_costs_bp": 90.0}
    line |= {"chance_to_know": 0.5, "chance_to_pay": 0.5}
    rows = [
        line | {"name": "3", "verdict": "go", "before_costs_bp": None},
        line | {"name": "9", "verdict": "stop", "chance_to_know": 0.9},
        line | {"name": "8", "verdict": "log", "chance_to_pay": 0.9},
        line | {"name": "7", "verdict": "log", "chance_to_know": 0.6},
        line | {"name": "6", "verdict": "team", "chance_to_pay": 0.9},
        line | {"name": "5", "verdict": "team", "chance_to_know": 0.7},
        line | {"name": "4", "verdict": "go", "new_information": False},
        line | {"name": "2", "verdict": "go", "chance_to_know": 0.9},
        line | {"name": "1", "verdict": "go", "chance_to_pay": 0.8},
    ]
    assert [row["name"] for row in in_order(rows)] == list("123456789")


def test_the_text_holds_the_numbers_and_the_chance_of_luck():
    hunch = answer(unmeasured(name="Hunch"))
    news = answer(card(**WORLD, name="News", reason="unjoined"))
    text = describe([hunch, news, answer(card())])
    assert text.splitlines()[:4] == [
        "GO  Silence",
        "    10,000 unseen cases in 10 years. Clearly visible from 1.05%. Reason: "
        "unread.",
        "    Does it know something, before costs? Expected: 1.50%. If that is real, "
        "the test shows it in 98% of cases.",
        "    Does it pay alone, after costs? Expected: 1.50%. If that is real, the "
        "test shows it in 98% of cases.",
    ]
    assert "Does it pay alone, after costs? Expected: unmeasured." in text
    assert (
        "    Careful: Nobody has measured this, so 1.50% before costs was assumed."
        in text
    )
    told = text[text.index("TEAM  News") :]
    assert "Reason: unjoined." in told and "in 47% of cases" in told
    assert "    Alone it would leave -0.15% after costs." in told
    luck = bench.lucky_chance(bench.ATTEMPTS + 1)
    assert text.endswith(f"has passed at least one is {luck:.0%}.")


def run(monkeypatch, path):
    monkeypatch.setattr(sys, "argv", ["ideas", str(path)])
    command.main()


def test_the_command_reads_a_file_and_knows_our_studies(tmp_path, monkeypatch, capsys):
    path = tmp_path / "cards.json"
    known = RAW | {"closest": "late-filings"}
    other = RAW | {"name": "Copy", "closest": "template"}
    path.write_text(json.dumps({"cards": [other, known]}))
    run(monkeypatch, path)
    text = capsys.readouterr().out
    assert text.startswith("GO  Silence\n")
    assert "STOP  Copy" in text and "no study called template" in text


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ({"ideas": []}, "must look like"),
        ({"cards": []}, "must look like"),
        ({"cards": [RAW | {"horizon": 10}]}, "Card 1, horizon"),
        ({"cards": [RAW, RAW]}, "appear twice: Silence"),
    ],
)
def test_the_command_says_what_is_wrong(content, message, tmp_path, monkeypatch):
    path = tmp_path / "cards.json"
    path.write_text(json.dumps(content))
    with pytest.raises(SystemExit, match=message):
        run(monkeypatch, path)


def test_the_command_needs_the_studies(tmp_path, monkeypatch):
    monkeypatch.setattr(command, "STUDIES", tmp_path)
    with pytest.raises(SystemExit, match="copy of the repository"):
        run(monkeypatch, tmp_path / "none.json")


def line(small, middle, large, **interrupted):
    """A kind of the catalogue. After 21 sessions four of five candidates are usable."""
    rows = {"small": small, "middle": middle, "large": large}
    fewer = {name: [x * 4 // 5 for x in row] for name, row in rows.items()}
    none = {name: [0] * 5 for name in rows}
    return {
        "candidates": {"tiny": [900] * 5} | rows,
        "usable": {"5": rows, "21": fewer, "63": none},
        "interrupted": {
            kind: {"middle": middle} for kind, middle in interrupted.items()
        },
    }


CASES = {
    "through": "2024-06-28",
    "years": ["2020", "2021", "2022", "2023", "2024"],
    "kinds": {
        "S-3": line(
            [100, 100, 100, 100, 50],
            [40, 50, 60, 70, 35],
            [10, 10, 20, 20, 10],
            **{"S-1": [0, 0, 8, 12, 9], "S-4": [40, 50, 60, 70, 35]},
        ),
        "S-1": line([0] * 5, [10] * 5, [5] * 5, **{"S-3": [9, 9, 2, 2, 2]}),
        "S-4": line([0] * 5, [90] * 5, [0] * 5),
    },
}
JULY = date(2024, 7, 1)
UNSEEN = {"test_from": 2020, "test_to": 2024, "seen_from": 1990, "seen_to": 1999}


@pytest.mark.parametrize(
    ("changes", "usable", "candidates"),
    [
        # 40, 50, 60 and 70, and 10, 10, 20 and 20. The running year does not count.
        ({"filings": ["S-3"]}, 56, 70),
        ({"filings": ["S-3"], "horizon": 5}, 70, 70),
        ({"filings": ["S-3"], "horizon": 63}, 0, 70),
        ({"filings": ["S-3"], "test_from": 2022}, 68, 85),
        ({"filings": ["S-3"], "group": "large"}, 12, 15),
        # Stocks that trade too little for a test never count.
        ({"filings": ["S-3"], "group": "small"}, 136, 170),
        # Naming a kind twice changes nothing.
        ({"filings": ["S-3", "S-3"]}, 56, 70),
        # What came together is taken away year by year and never below zero: of S-3
        # 32, 40, 48 - 8 and 56 - 12, of S-1 8 - 9 (none), none, 8 - 2 and 8 - 2.
        ({"filings": ["S-3", "S-1"]}, (156 + 48 + 12 + 16) / 4, (260 + 1 + 1 + 36) / 4),
        # All of S-3 in the middle group comes with an S-4.
        ({"filings": ["S-3", "S-4"]}, 12 + 72, 15 + 90),
        # Only years that nobody has used say how many cases a test gets.
        ({"filings": ["S-3"], "seen_from": 2005, "seen_to": 2021}, 68, 85),
        ({"filings": ["S-3"], "seen_from": 2021, "seen_to": 2030}, 40, 50),
        # Other stocks make no year seen. With none left, the last three speak.
        (
            {
                "filings": ["S-3"],
                "seen_from": 2005,
                "seen_to": 2021,
                "other_stocks": "Those of Canada.",
            },
            56,
            70,
        ),
        ({"filings": ["S-3"], "seen_from": 2005, "seen_to": 2030}, 184 / 3, 230 / 3),
    ],
)
def test_the_catalogue_counts_instead_of_the_card(changes, usable, candidates):
    found = counted(card(**UNSEEN | changes), CASES, JULY)
    assert found.cases_a_year == pytest.approx(usable or 0.01)
    said = f"{usable:,.0f} usable cases a year of {candidates:,.0f} candidates"
    assert said in found.cases_from


def test_a_kind_that_the_catalogue_does_not_list_stops_the_count():
    """It may be misspelled, or too rare to know how often it interrupts another."""
    found = counted(card(**UNSEEN, filings=["S-3", "S-9"]), CASES, JULY)
    assert found.cases_a_year == 0.01 and "does not list S-9" in found.cases_from


def test_a_sign_with_an_event_report_starts_late_in_2004():
    """The item numbers are from August 2004, and the first quiet days do not count."""
    rows = {"middle": [100, 100], "large": [0, 0], "small": [0, 0]}
    kind = {"candidates": rows, "usable": {"21": rows}, "interrupted": {}}
    cases = {
        "through": "2006-06-30",
        "years": ["2004", "2005"],
        "kinds": {"S-3": kind, "8-K 5.05": kind},
    }
    asked = UNSEEN | {"test_from": 2004, "test_to": 2005}
    both = counted(card(**asked, filings=["S-3", "8-K 5.05"]), cases, JULY)
    assert both.cases_a_year == (100 + 200) / 2
    assert counted(card(**asked, filings=["S-3"]), cases, JULY).cases_a_year == 100


def test_years_before_the_catalogue_hold_no_cases():
    """Otherwise a card could add unseen years for which nobody counted anything."""
    asked = card(**UNSEEN | {"test_from": 2005, "filings": ["S-3"]})
    found = counted(asked, CASES, JULY)
    assert found.test_from == 2020 and found.cases_a_year == pytest.approx(56)
    assert fresh_years(found, JULY) == pytest.approx(4.5, abs=0.01)


def test_a_card_without_filings_keeps_its_number():
    assert counted(card(), CASES, JULY) == card()


def test_a_card_that_counts_too_many_cases_is_stopped(tmp_path, capsys, monkeypatch):
    cards, cases = tmp_path / "cards.json", tmp_path / "cases.json"
    raw = RAW | UNSEEN | {"filings": ["S-1"]}
    cards.write_text(json.dumps({"cards": [raw]}))
    cases.write_text(json.dumps(CASES))
    monkeypatch.setattr(sys, "argv", ["ideas", str(cards), "--cases", str(cases)])
    command.main()
    said = capsys.readouterr().out
    assert (
        "Silence: The catalogue has 12 usable cases a year of 15 candidates, " in said
    )
    assert "stop" in said.lower()
