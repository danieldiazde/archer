"""Every study keeps the promises of docs/building.md, without reading its numbers."""

import re
from datetime import date, datetime
from pathlib import Path

import pytest

from archer.events import bench

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "docs" / "studies"
TEMPLATE = FOLDER / "template.md"
PLANS = sorted(path for path in FOLDER.glob("*.md") if path != TEMPLATE)
# Registered before the template existed. A frozen plan keeps its shape.
EARLIER = {
    "ceo-departures",
    "crowd-jumps",
    "crowd-jumps-repeat",
    "crowd-jumps-revision",
    "earnings-drift",
    "late-filings",
    "report-changes",
    "small-offers",
    "unseen-releases",
}
# These use the rule of the first crowd study and say so.
SAME_RULE = {"crowd-jumps-repeat", "crowd-jumps-revision"}
NOT_RUN = "Not run yet."
LONGEST_GUIDE = 750


def parts(text: str) -> dict[str, str]:
    """What stands below each heading of the second level."""
    found = re.split(r"(?m)^## (.+)$", text)[1:]
    return dict(zip(found[::2], (x.strip() for x in found[1::2]), strict=True))


def rows(text: str) -> dict[str, str]:
    """The first cell of every table row and the text of its other cells."""
    lines = [x.strip("| ").split("|") for x in text.splitlines() if x.startswith("|")]
    return {first.strip(): "|".join(rest).strip() for first, *rest in lines}


def registered(text: str) -> date | None:
    found = re.search(r"(?m)^Registered (\w+ \d{1,2}, \d{4})\b", text)
    return datetime.strptime(found[1], "%B %d, %Y").date() if found else None


def faults(name: str, text: str) -> list[str]:
    """What a plan lacks. Every plan needs the first few, newer ones all of them."""
    found, own = [], parts(text)
    if registered(text) is None:
        found.append("no date of registration")
    found += [
        f"no part {x!r}" for x in ("Plan", "Known limits", "Result") if x not in own
    ]
    if name not in SAME_RULE:
        for word in ("passes", "fails"):
            if not re.search(rf"\*\*[^*\n]*\b{word}\*\*", own.get("Plan", "")):
                found.append(f"no rule for when it {word}")
        if "nconclusive" not in own.get("Plan", ""):
            found.append("no word on what is inconclusive")
    return found if name in EARLIER else found + new_faults(own)


def new_faults(own: dict[str, str]) -> list[str]:
    model = parts(TEMPLATE.read_text(encoding="utf8"))
    if list(own) != list(model):
        return [f"the parts are {list(own)}, not {list(model)}"]
    found = []
    for title, text in own.items():
        prose = re.sub(r"(?s)```.*?```|`[^`\n]*`", "", text)
        if left := re.search(r"<[^<>\n]+>", prose):
            found.append(f"{left[0]} is not filled in under {title!r}")
        if not text:
            found.append(f"nothing under {title!r}")
    for title in ("What each result means", "Is the comparison fair?"):
        given = rows(own[title])
        for question in rows(model[title]):
            if not given.get(question):
                found.append(f"no answer to {question!r}")
    if "](" not in own["What is known"]:
        found.append("no source for what is known")
    if not re.search(r"(?m)^\|.*\d", own["What it can detect"]):
        found.append("no table of what it can detect")
    return found


def attempts() -> list[tuple[str, str]]:
    """The study and the result of every row in the list of attempts."""
    page = ROOT / "docs/decisions/0015-stopping-rule.md"
    listed = parts(page.read_text(encoding="utf8"))["Attempts so far"]
    return re.findall(r"(?m)^\| \[.+?\]\(\.\./studies/(.+?)\.md\) \| (.+) \|$", listed)


@pytest.mark.parametrize("path", PLANS, ids=lambda path: path.stem)
def test_a_plan_says_what_the_guide_asks(path):
    assert not faults(path.stem, path.read_text(encoding="utf8"))


def test_every_plan_is_in_the_list_of_attempts_with_its_state():
    listed = attempts()
    assert {name for name, _ in listed} == {path.stem for path in PLANS}
    for path in PLANS:
        result = parts(path.read_text(encoding="utf8"))["Result"]
        open_rows = [
            text.startswith("Not run") for name, text in listed if name == path.stem
        ]
        # A plan with two parts can have one result and wait for the other.
        assert all(open_rows) if result == NOT_RUN else not all(open_rows), path.stem


def test_the_common_test_counts_every_attempt():
    assert len(attempts()) == bench.ATTEMPTS


def test_the_earlier_plans_still_exist():
    assert EARLIER <= {path.stem for path in PLANS}


def test_the_guide_stays_short_enough_to_be_read():
    text = (ROOT / "docs/building.md").read_text(encoding="utf8")
    assert len(text.split()) <= LONGEST_GUIDE


GOOD = (FOLDER / "late-filings-fair.md").read_text(encoding="utf8")


@pytest.mark.parametrize(
    ("old", "new", "fault"),
    [
        ("Registered December", "Written December", "no date of registration"),
        ("**It fails**", "It fails", "no rule for when it fails"),
        ("**It passes**", "It passes", "no rule for when it passes"),
        ("## Known limits", "## Limits", "the parts are"),
        ("## Is the comparison fair?", "### Is the comparison fair?", "the parts are"),
        ("| Inconclusive | ", "| Unclear | ", "no answer to 'Inconclusive'"),
        ("| How else do the sides differ? | ", "| Other | ", "no answer to 'How else"),
        (
            "## Known limits\n",
            "## Known limits\n\n- <What is missing>",
            "not filled in",
        ),
    ],
)
def test_a_gap_in_a_new_plan_is_noticed(old, new, fault):
    assert faults("new", GOOD) == []
    assert GOOD.count(old) >= 1
    found = faults("new", GOOD.replace(old, new))
    assert any(fault in line for line in found), found


@pytest.mark.parametrize("title", ["What is known", "What it can detect", "Run it"])
def test_an_empty_part_of_a_new_plan_is_noticed(title):
    text = parts(GOOD)[title]
    assert faults("new", GOOD.replace(text, ""))


def test_the_empty_template_is_no_plan():
    text = TEMPLATE.read_text(encoding="utf8")
    found = faults("new", text)
    assert "no date of registration" in found
    assert sum("not filled in" in line for line in found) >= 8


def test_the_order_of_the_parts_counts():
    limits, rule = parts(GOOD)["Known limits"], parts(GOOD)["Run it"]
    swapped = GOOD.replace(limits, "@").replace(rule, limits).replace("@", rule)
    swapped = swapped.replace("## Known limits", "@").replace(
        "## Run it", "## Known limits"
    )
    assert "the parts are" in faults("new", swapped.replace("@", "## Run it"))[0]
