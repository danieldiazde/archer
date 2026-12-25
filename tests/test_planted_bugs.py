"""A planted bug is only useful while it still fits the code.

The slow run that plants them is separate. This shows an outdated entry on every push.
"""

import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
BUGS = runpy.run_path(str(ROOT / "scripts" / "planted_bugs.py"))["BUGS"]


@pytest.mark.parametrize("bug", BUGS, ids=lambda bug: bug.name)
def test_the_bug_still_fits_the_code(bug):
    text = (ROOT / "src" / "archer" / bug.file).read_text(encoding="utf8")
    assert text.count(bug.find) == 1 and bug.find != bug.replace
    assert (ROOT / "tests" / bug.tests).is_file()


def test_every_bug_has_its_own_name():
    names = [bug.name for bug in BUGS]
    assert len(names) == len(set(names))
