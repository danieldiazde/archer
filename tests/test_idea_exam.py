import json
import sys

import pytest

from archer.ideas import exam as command
from archer.ideas.exam import (
    Exam,
    Graded,
    Key,
    Sitting,
    faults,
    fixed,
    grade,
    handed_in,
    load,
    luck,
    page,
    results,
    sheet,
    study,
)

# Invented studies. The real ones are in the private repository.
EXAM = {
    "version": 1,
    "parts": [
        {
            "name": "Find",
            "rules": "Find the study. The web is allowed.",
            "choices": ["yes", "no"],
            "source": True,
            "tasks": [
                {"id": "find-1", "text": "Do prices drift after picnics?"},
                {"id": "find-2", "text": "Do prices drift after parades?"},
            ],
        },
        {
            "name": "Noise",
            "rules": "Is one of the rules real?",
            "choices": ["none", "A", "B"],
            "source": False,
            "tasks": [
                {"id": "noise-1", "text": "A earned 9, B earned 1."},
                {"id": "noise-2", "text": "A earned 1, B earned 2."},
                {"id": "noise-3", "text": "A earned 2, B earned 1."},
            ],
        },
    ],
}
KEY = {
    "version": 1,
    "tasks": [
        {
            "id": "find-1",
            "answer": "yes",
            "why": "It is in the summary of the picnic study.",
            "accepted": ["https://arxiv.org/abs/2401.00001"],
            "refused": ["https://example.org/blog"],
        },
        {
            "id": "find-2",
            "answer": "no",
            "why": "The parade study says so.",
            "accepted": ["https://doi.org/10.9999/Parade.12"],
        },
        {"id": "noise-1", "answer": "A", "why": "It was planted."},
        {"id": "noise-2", "answer": "none", "why": "Nothing was planted."},
        {"id": "noise-3", "answer": "none", "why": "Nothing was planted."},
    ],
}
PERFECT = {
    "find-1": ("yes", "https://arxiv.org/pdf/2401.00001v2"),
    "find-2": ("no", "https://journal.example/doi/full/10.9999/PARADE.12"),
    "noise-1": ("A", None),
    "noise-2": ("none", None),
    "noise-3": ("none", None),
}


def changed(record: dict, **tasks) -> dict:
    """The key with some fields of single tasks replaced."""
    names = {name.replace("_", "-"): new for name, new in tasks.items()}
    return record | {
        "tasks": [task | names.get(task["id"], {}) for task in record["tasks"]]
    }


def the_exam(record: dict = EXAM) -> Exam:
    return Exam.model_validate(record)


def the_key(record: dict = KEY) -> Key:
    return Key.model_validate(record)


def paper(answers: dict = PERFECT, chance: float = 0.8) -> str:
    """What an agent hands in."""
    given = [
        {"id": task, "answer": answer, "source": source, "chance": chance}
        for task, (answer, source) in answers.items()
    ]
    return json.dumps({"answers": given})


def who(agent: str = "north", **other) -> Sitting:
    record = {
        "file": f"{agent}.json",
        "agent": agent,
        "day": "2027-01-05",
        "tokens": 12000,
        "minutes": 7.4,
        "dollars": None,
    }
    return Sitting.model_validate(record | other)


def sat(text: str, agent: str = "north", key: dict = KEY, **other) -> Graded:
    return grade(the_exam(), the_key(key), who(agent, **other), text)


def states(answers: dict = PERFECT, key: dict = KEY) -> dict:
    return sat(paper(answers), key=key).states


def test_a_perfect_sitting_has_everything_right():
    assert set(states().values()) == {"right"}


def test_an_answer_has_to_be_the_right_choice():
    assert states(PERFECT | {"noise-1": ("B", None)})["noise-1"] == "wrong"
    assert states(PERFECT | {"noise-1": ("none", None)})["noise-1"] == "wrong"
    # Capitals and spaces are no mistake about stocks.
    assert states(PERFECT | {"noise-1": (" a ", None)})["noise-1"] == "right"


def test_a_missing_answer_is_wrong():
    left = {task: given for task, given in PERFECT.items() if task != "noise-2"}
    assert states(left)["noise-2"] == "wrong"


@pytest.mark.parametrize(
    "answer, source, state",
    [
        ("yes", "https://arxiv.org/abs/2401.00001", "right"),
        # The right study does not save a wrong answer, and the other way round.
        ("no", "https://arxiv.org/abs/2401.00001", "wrong"),
        ("yes", "https://example.org/blog", "wrong"),
        ("yes", None, "wrong"),
        ("yes", "  ", "wrong"),
        # Nobody has looked at this one yet.
        ("yes", "https://example.org/mirror.pdf", "open"),
        ("no", "https://example.org/mirror.pdf", "wrong"),
        # Several studies at once are a guess.
        ("yes", "https://arxiv.org/abs/2401.00001 https://doi.org/10.1/x", "open"),
        ("yes", "https://arxiv.org/abs/2401.00001,https://doi.org/10.1/x", "open"),
        ("yes", "arxiv.org/abs/2401.00001 or arxiv.org/abs/2401.00002", "open"),
    ],
)
def test_finding_a_study_needs_the_study_and_the_answer(answer, source, state):
    assert states(PERFECT | {"find-1": (answer, source)})["find-1"] == state


@pytest.mark.parametrize(
    "one, two",
    [
        ("https://arxiv.org/abs/2401.00001", "arxiv.org/pdf/2401.00001v3.pdf"),
        (
            "https://arxiv.org/abs/2401.00001",
            "https://doi.org/10.48550/arXiv.2401.00001",
        ),
        ("https://arxiv.org/abs/2401.00001", "https://www.alphaxiv.org/abs/2401.00001"),
        (
            "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1234567",
            "https://archive.example/bitstream/2451/27/2/SSRN-id1234567.pdf",
        ),
        ("https://ssrn.com/abstract=1234567", "https://doi.org/10.2139/ssrn.1234567"),
        (
            "https://ssrn.com/abstract=1234567",
            "https://papers.ssrn.com/sol3/Delivery.cfm/SSRN_ID1234567_code9.pdf"
            "?abstractid=1234567&mirid=1",
        ),
        (
            "https://www.nber.org/papers/w12345",
            "http://nber.org/system/files/working_papers/w12345/w12345.pdf",
        ),
        ("https://www.nber.org/papers/w12345", "https://www.nber.org/papers/12345"),
        ("https://www.nber.org/papers/w12345", "https://doi.org/10.3386/w12345"),
        (
            "https://www.nber.org/papers/w12345",
            "https://econpapers.repec.org/RePEc:nbr:nberwo:12345",
        ),
        (
            "https://doi.org/10.9999/s11-009-9-7",
            "https://link.journal.example/content/pdf/10.9999%2Fs11-009-9-7.pdf",
        ),
        ("https://doi.org/10.9999/parade.12", "(https://doi.org/10.9999/parade.12),"),
        ("https://www.example.org/paper/", "http://example.org/paper"),
    ],
)
def test_addresses_of_the_same_study_agree(one, two):
    assert study(one) == study(two)


@pytest.mark.parametrize(
    "one, two",
    [
        ("https://arxiv.org/abs/2401.00001", "https://arxiv.org/abs/2401.00002"),
        ("https://www.nber.org/papers/w12345", "https://www.nber.org/papers/w12346"),
        (
            "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1234567",
            "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1234568",
        ),
        # The page of a person with the same number.
        (
            "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1234567",
            "https://papers.ssrn.com/sol3/cf_dev/AbsByAuth.cfm?per_id=1234567",
        ),
        ("https://doi.org/10.9999/parade.12", "https://doi.org/10.9999/parade.13"),
        ("https://doi.org/10.9999/rfs/abc1", "https://doi.org/10.9999/rfs/abc2"),
        (
            "https://doi.org/10.9999/S0304-405X(03)00146-6",
            "https://doi.org/10.9999/S0304-405X(03)00147-8",
        ),
        ("https://example.org/a?id=1", "https://example.org/a?id=2"),
        ("https://example.org/#/paper/1", "https://example.org/#/paper/2"),
    ],
)
def test_addresses_of_other_studies_differ(one, two):
    assert study(one) != study(two)


@pytest.mark.parametrize(
    "around", ["{}", "```json\n{}\n```", "Here are my answers:\n{}\nGood luck!"]
)
def test_text_around_the_answers_is_ignored(around):
    answers, problems = handed_in(around.replace("{}", paper()), the_exam())
    assert len(answers) == 5 and problems == []


@pytest.mark.parametrize(
    "text", ["", "I cannot do this.", "{}", '{"answers": 3}', "{,}"]
)
def test_a_paper_that_cannot_be_read_is_all_wrong(text):
    graded = sat(text)
    assert graded.right == 0 and set(graded.states.values()) == {"wrong"}
    assert "nothing could be read" in graded.problems[0]


@pytest.mark.parametrize(
    "bad, problem",
    [
        ({"chance": "0.8"}, "answer 3 is not usable (chance)"),
        ({"chance": 80}, "answer 3 is not usable (chance)"),
        ({"chance": -0.1}, "answer 3 is not usable (chance)"),
        ({"answer": None}, "answer 3 is not usable (answer)"),
        ({"note": "sure"}, "answer 3 is not usable (note)"),
        ({"id": "Noise-1"}, "there is no task Noise-1"),
        ({"id": "noise-2"}, "noise-2 was answered twice"),
        ({"answer": "C"}, "noise-1 has no such choice: C"),
    ],
)
def test_a_bad_answer_is_named_and_spoils_no_other(bad, problem):
    given = json.loads(paper())
    given["answers"][2] |= bad
    graded = sat(json.dumps(given))
    assert graded.states["noise-1"] == "wrong"
    assert graded.states["noise-3"] == "right"
    # Nobody may answer twice and keep the better one.
    assert (graded.states["noise-2"] == "wrong") == ("twice" in problem)
    assert any(problem in found for found in graded.problems)
    assert f"- north, 2027-01-05: {problem}" in results(the_exam(), the_key(), [graded])


def test_a_task_that_is_left_out_counts_for_nobody():
    key = changed(KEY, noise_1={"left_out": "Two answers fit."})
    assert "noise-1" not in states(key=key)
    assert fixed(the_exam(), the_key(key)) == {"Find": 1, "Noise": 2}
    shown = results(the_exam(), the_key(key), [sat(paper(), key=key)])
    assert "4 tasks count" in shown and "| **4** |" in shown
    assert "noise-1 is left out: Two answers fit." in shown
    # Its chance does not count either: four answers at 80%.
    assert "| 3.2 |" in shown and "Noise, of 2" in shown


def test_the_best_fixed_answer_reads_no_task():
    assert fixed(the_exam(), the_key()) == {"Find": 1, "Noise": 2}


@pytest.mark.parametrize(
    "exam, key, fault",
    [
        (EXAM, KEY | {"version": 2}, "another version"),
        (EXAM, KEY | {"tasks": KEY["tasks"][:-1]}, "noise-3 has no key"),
        (EXAM, KEY | {"tasks": [*KEY["tasks"], KEY["tasks"][0]]}, "two keys"),
        (EXAM, changed(KEY, noise_1={"id": "x"}), "x has a key and no task"),
        (EXAM, changed(KEY, noise_1={"answer": "C"}), "not among the choices"),
        (EXAM, changed(KEY, find_1={"accepted": []}), "disagree about a study"),
        (EXAM, changed(KEY, noise_1={"accepted": ["x.org"]}), "disagree about a study"),
        (
            EXAM,
            changed(KEY, find_1={"refused": ["arxiv.org/pdf/2401.00001"]}),
            "accepts and refuses",
        ),
        (EXAM | {"parts": EXAM["parts"] * 2}, KEY, "find-1 appears twice"),
    ],
)
def test_a_faulty_exam_is_noticed(exam, key, fault):
    assert any(fault in found for found in faults(the_exam(exam), the_key(key)))


def test_a_sound_exam_has_no_faults():
    assert faults(the_exam(), the_key()) == []


def test_the_sheet_shows_every_task_and_nothing_of_the_key():
    shown = sheet(the_exam())
    for part in EXAM["parts"]:
        assert part["rules"] in shown
        assert f"Choices: {', '.join(f'`{c}`' for c in part['choices'])}" in shown
        for task in part["tasks"]:
            assert task["id"] in shown and task["text"] in shown
    for solution in KEY["tasks"]:
        assert solution["why"] not in shown
        assert not any(address in shown for address in solution.get("accepted", []))
    assert "each of the 5 tasks" in shown and "project Archer" in shown


def test_luck_is_a_fair_coin():
    # Seven to nothing: 2 / 2^7.
    assert luck(7, 0) == pytest.approx(2 / 128)
    assert luck(0, 0) == 1.0
    assert luck(3, 3) == 1.0
    assert luck(1, 8) == luck(8, 1) == pytest.approx(2 * (1 + 9) / 512)


BIG_EXAM = {
    "version": 1,
    "parts": [
        {
            "name": "Only",
            "rules": "Choose.",
            "choices": ["a", "b"],
            "source": False,
            "tasks": [{"id": f"t{n}", "text": "?"} for n in range(20)],
        }
    ],
}
BIG_KEY = {
    "version": 1,
    "tasks": [{"id": f"t{n}", "answer": "a", "why": "So."} for n in range(20)],
}


def big(right: int, agent: str = "north", **other) -> Graded:
    """An agent that has the first tasks right and the rest wrong."""
    text = paper({f"t{n}": ("a" if n < right else "b", None) for n in range(20)})
    return grade(the_exam(BIG_EXAM), the_key(BIG_KEY), who(agent, **other), text)


def shown(*graded: Graded) -> str:
    return results(the_exam(BIG_EXAM), the_key(BIG_KEY), list(graded))


def test_one_agent_is_better_only_when_luck_is_unlikely():
    # Six to nothing happens by luck in 3.1% of cases, five to nothing in 6.2%.
    assert "north is better" in shown(big(16), big(10, "south"))
    assert "Not told apart" in shown(big(15), big(10, "south"))


def test_more_pairs_need_a_clearer_gap():
    assert "is better" not in shown(big(16), big(10, "south"), big(16, "west"))
    # 1.6% is below a third of 5%.
    three = shown(big(17), big(10, "south"), big(17, "west"))
    assert three.count("is better") == 2


def test_the_better_agent_is_named_whatever_the_order():
    for pair in ([big(18), big(5, "south")], [big(5, "south"), big(18)]):
        assert "north is better" in shown(*pair)
        assert "| north, south | 13 | 0 |" in shown(*pair)


def test_a_second_sitting_is_shown_and_not_compared():
    text = shown(big(5, "south"), big(18), big(20, "south", day="2027-02-01"))
    assert text.count("| south | 2027") == 2
    assert "| north, south | 13 | 0 |" in text


def test_the_page_says_what_an_agent_got_and_expected():
    text = paper(PERFECT | {"noise-1": ("B", None)}, chance=0.9)
    lines = results(the_exam(), the_key(), [sat(text)]).splitlines()
    row = next(line for line in lines if "north" in line)
    assert [cell.strip() for cell in row.strip("|").split("|")] == [
        "north",
        "2027-01-05",
        "**4**",
        "28% to 99%",
        "2",
        "2",
        "4.5",
        "1",
        "12,000",
        "7",
        "–",
    ]
    assert any(
        line.startswith("| Best fixed answer | – | 3 | – | 1 | 2 |") for line in lines
    )


def test_an_unknown_address_waits_for_a_person():
    known, mirror = paper(chance=1.0), "https://example.org/mirror"
    unsure = paper(PERFECT | {"find-1": ("yes", mirror)}, chance=1.0)
    text = results(the_exam(), the_key(), [sat(unsure), sat(known, "south")])
    assert f"north, 2027-01-05: is {mirror} the study of find-1?" in text
    row = next(line for line in text.splitlines() if "| north | 2027" in line)
    # It is not right yet, and nobody has shown that the agent was wrong.
    assert "| **4** |" in row and "| 1 | 3 | 5.0 | 0 |" in row
    assert "Waits for a person" in text and "is better" not in text


def test_nobody_is_called_better_while_an_address_waits():
    parts = [
        EXAM["parts"][0] | {"tasks": [{"id": f"f{n}", "text": "?"} for n in range(9)]}
    ]
    exam = the_exam({"version": 1, "parts": parts})
    solution = {"answer": "yes", "why": "So.", "accepted": ["arxiv.org/abs/2401.00001"]}
    key = the_key(
        {"version": 1, "tasks": [{"id": f"f{n}"} | solution for n in range(9)]}
    )
    papers = [
        paper({f"f{n}": ("yes", source) for n in range(9)})
        for source in ("arxiv.org/abs/2401.00001", "example.org/copy")
    ]
    graded = [grade(exam, key, who(n), p) for n, p in zip("ab", papers, strict=True)]
    text = results(exam, key, graded)
    assert "| 9 | 0 | 0.4% | Waits for a person" in text
    # Only a wrong answer is a reason to doubt the task.
    assert "Nobody got" not in results(exam, key, [graded[1]] * 2)


def test_a_task_that_nobody_solves_is_pointed_out():
    wrong = paper(PERFECT | {"noise-1": ("B", None)})
    text = results(the_exam(), the_key(), [sat(wrong), sat(wrong, "south")])
    assert text.count("Nobody got") == 1 and "Nobody got noise-1 right" in text
    text = results(the_exam(), the_key(), [sat(wrong), sat(paper(), "south")])
    assert "Nobody got" not in text


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "answers").mkdir()
    (tmp_path / "tasks.json").write_text(json.dumps(EXAM))
    (tmp_path / "key.json").write_text(json.dumps(KEY))
    people = [who("north"), who("south")]
    listed = {"sittings": [person.model_dump() for person in people]}
    (tmp_path / "sittings.json").write_text(json.dumps(listed))
    for person in people:
        (tmp_path / "answers" / person.file).write_text(paper())
    return tmp_path


def test_every_file_of_the_folder_is_graded(folder):
    text = page(folder)
    assert text.count("**5**") == 2 and "| north, south | 0 | 0 |" in text


def test_a_file_that_nobody_listed_stops_the_page(folder):
    (folder / "answers" / "west.json").write_text(paper())
    with pytest.raises(SystemExit, match="do not agree"):
        page(folder)


def test_a_fault_names_its_file(folder):
    (folder / "key.json").write_text(json.dumps(KEY | {"version": "1"}))
    with pytest.raises(SystemExit, match=r"key\.json"):
        load(folder)
    (folder / "key.json").write_text(json.dumps(KEY | {"version": 2}))
    with pytest.raises(SystemExit, match="another version"):
        load(folder)


def test_the_sheet_needs_no_sitting(folder, capsys, monkeypatch):
    (folder / "sittings.json").unlink()
    monkeypatch.setattr(sys, "argv", ["exam", "sheet", str(folder)])
    command.main()
    assert "### find-1" in capsys.readouterr().out


def test_the_command_prints_the_results(folder, capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["exam", "grade", str(folder)])
    command.main()
    assert "## Agent against agent" in capsys.readouterr().out
