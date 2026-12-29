"""Open leads in finished studies, with invented results."""

from archer.ideas import leads


def part(low, high, events=100, effect=None):
    effect = (low + high) / 2 if effect is None else effect
    return {"events": events, "main_bp": effect, "low_bp": low, "high_bp": high}


def test_a_lead_is_a_big_part_that_excludes_zero_and_was_not_the_question():
    study = {
        "verdict": "inconclusive",
        "first": part(10, 30) | {"by_group": {"small": part(100, 200)}},
        # The nearer end is 40 from zero and the half-width is 10: 4 half-widths.
        "second": part(10, 30) | {"by_group": {"small": part(40, 60)}},
        "main": part(10, 30),
        "secondary": {
            "falls": part(-90, -30),  # costs alone do this
            "rises": part(20, 30),  # 20 / 5 = 4
            "touches_low": part(0, 50),
            "touches_high": part(-50, 0),
            "both_sides": part(-10, 50),
            "too_few": part(10, 30, events=99),
            "empty": {"events": 0, "main_bp": None},
            "no_range": {"events": 500, "main_bp": 5.0, "low_bp": None},
        },
        "list": [part(1, 3)],  # 1 / 1 = 1
    }
    found = leads.find({"one": study})
    # Clearest first: 4, 4, 2 and 1 half-widths.
    assert [x["part"] for x in found["leads"]] == [
        "second/by_group/small",
        "secondary/rises",
        "first/by_group/small",
        "list/0",
    ]
    assert found["leads"][0] == {
        "study": "one",
        "part": "second/by_group/small",
        "events": 100,
        "effect_bp": 50,
        "low_bp": 40,
        "high_bp": 60,
        "only_companies": False,
    }
    # The four leads, one loss and three ranges with zero. Main parts and 99 events
    # are out.
    assert found["looked_at"] == 8
    assert found["by_luck"] == 0.2
    assert found["studies"] == [
        {"study": "one", "verdict": "inconclusive", "looked_at": 8, "leads": 4}
    ]
    assert "other stocks or other years" in found["note"]
    assert "overlap" in found["note"]


def test_a_range_without_luck_in_time_is_marked():
    cut = part(10, 30) | {"range_covers": "companies"}
    whole = part(10, 30) | {"range_covers": "companies and time"}
    cut["by_group"] = {"small": part(10, 30)}
    found = leads.find({"one": {"verdict": "fail", "a": cut, "b": whole}})
    marks = {lead["part"]: lead["only_companies"] for lead in found["leads"]}
    assert marks == {"a": True, "a/by_group/small": True, "b": False}


def test_a_study_that_passed_gives_no_leads_and_no_chances():
    found = leads.find({"won": {"verdict": "pass", "cut": part(10, 30)}})
    assert found["leads"] == [] and found["looked_at"] == 0
    assert found["studies"] == [
        {"study": "won", "verdict": "pass", "looked_at": 0, "leads": 0}
    ]


def test_the_older_years_of_a_form_are_no_leads():
    """They only search. A sign that did not repeat is no open question."""
    signs = {"shelf": {"older": part(10, 30), "recent": part(-20, 30)}}
    found = leads.find({"sweep": {"verdict": "inconclusive", "signs": signs}})
    assert found["leads"] == [] and found["looked_at"] == 0
    assert found["studies"][0]["verdict"] == "inconclusive"


def test_old_and_broken_results_do_not_stop_the_rest():
    old = {"verdict": "fail", "horizons": {"5": {"events": 900, "low_bp": 1}}}
    good = {"verdict": "fail", "cut": part(10, 30)}
    results = {
        "z_good": good,
        "old": old,
        "a_list": [1, 2],
        "nothing": None,
        "no_verdict": {"cut": part(10, 30)},
        "words": {"verdict": "fail", "cut": part(10, 30) | {"low_bp": "x"}},
        "swapped": {"verdict": "fail", "a": part(1, 2), "cut": part(30, 10)},
        "not_a_number": {"verdict": "fail", "cut": part(10, float("nan"))},
    }
    found = leads.find(results)
    assert [(s["study"], s["verdict"], s["looked_at"]) for s in found["studies"]] == [
        ("a_list", None, 0),
        ("no_verdict", None, 0),
        ("not_a_number", None, 0),
        ("nothing", None, 0),
        ("old", "fail", 0),
        ("swapped", None, 0),
        ("words", None, 0),
        ("z_good", "fail", 1),
    ]
    assert [x["study"] for x in found["leads"]] == ["z_good"]
    assert found["looked_at"] == 1
