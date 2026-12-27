"""Nothing stays in the repository that nobody uses.

Every check starts from what really starts, the list [tool.archer] in pyproject.toml.
Tests do not count as users. docs/verification.md says what to do when one fails.
"""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from health import lost_files, lost_pages, lost_parts, modules, uncalled, used

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src"
SETTINGS = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))
STARTS = SETTINGS["tool"]["archer"]
CALLED = STARTS["called"]
RUNNER = {f"{m}.{name}" for m, names in STARTS["runner"].items() for name in names}


def test_every_part_of_the_code_is_used():
    assert {*STARTS["runner"], *STARTS["by_hand"]} <= modules(SOURCE).keys()
    assert lost_parts(SOURCE, STARTS["by_hand"], RUNNER | CALLED.keys()) == set()


def test_every_function_is_called():
    found = uncalled(SOURCE, ROOT / "scripts")
    called = {name.rpartition(".")[2] for name in CALLED}
    known = called | {name.rpartition(".")[2] for name in RUNNER}
    assert {name: at for name, at in found.items() if name not in known} == {}
    # An exception that is no longer needed would hide the next dead function.
    assert called - found.keys() == set()


def test_every_package_is_used():
    done = subprocess.run(
        [sys.executable, "-m", "deptry", ".", "--no-ansi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr


def test_every_page_can_be_found():
    assert lost_pages(ROOT) == set()


def test_every_other_file_is_named_somewhere():
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True
    )
    if listed.returncode:
        pytest.skip("Only a checkout knows which files belong to it.")
    files = {
        name: (ROOT / name).read_text(encoding="utf8", errors="ignore")
        for name in filter(None, listed.stdout.split("\0"))
        if (ROOT / name).is_file()
    }
    assert lost_files(files) == set()


# The checks themselves, on invented files. A check that finds nothing is useless.


@pytest.fixture
def firm(tmp_path):
    """A package whose new part borrows one function from an old one."""
    files = {
        "firm/__init__.py": "",
        "firm/start.py": """
from . import engine
from .old import borrowed
import firm.plain
LIMIT = engine.speed()
def run():
    return borrowed() + firm.plain.number() + LIMIT
""",
        "firm/engine.py": """
from .passed_on import deep
def speed():
    return deep()
def never():
    return speed()
""",
        # It only passes on what it imports itself.
        "firm/passed_on.py": "from .deep import deep\n",
        "firm/deep.py": "def deep(): return 1\n",
        "firm/plain.py": "def number(): return 2\n",
        "firm/old.py": """
from .older import Portfolio
SIZE: int = 4
SIZE += 1
type Rows = list[int]
def borrowed():
    return 1
def register():
    return Portfolio(SIZE)
""",
        "firm/older.py": "from .old import Rows\nclass Portfolio:\n    rows: Rows\n",
        "firm/command.py": """
from . import engine
def main(): engine.never()
def forgotten(): pass
if __name__ == "__main__":
    main()
""",
        "firm/attic/__init__.py": "print('hello')\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
    return tmp_path


OLD = {"firm.old.SIZE", "firm.old.Rows", "firm.old.register", "firm.older.Portfolio"}
RUN = ["firm.start.run"]


def test_one_borrowed_function_does_not_save_an_old_module(firm):
    lost = {"firm.engine.never", "firm.command", "firm.command.main", "firm.attic"}
    lost |= OLD | {"firm.command.forgotten"}
    assert lost_parts(firm, [], RUN) == lost


def test_a_command_uses_what_it_runs_and_nothing_else(firm):
    lost = OLD | {"firm.attic", "firm.command.forgotten"}
    assert lost_parts(firm, ["firm.command"], RUN) == lost


def test_a_named_part_counts_with_everything_it_needs(firm):
    found = lost_parts(firm, ["firm.command"], [*RUN, "firm.old.register"])
    assert found == {"firm.attic", "firm.command.forgotten"}


def test_dead_parts_of_a_module_in_use_are_found(firm):
    path = firm / "firm/start.py"
    # Two that only call each other, a constant, and one with an everyday name.
    dead = "def ping(): pong()\ndef pong(): ping()\nLEAST = 3\ndef number(): pass\n"
    path.write_text(path.read_text() + dead)
    names = {f"firm.start.{name}" for name in ("ping", "pong", "LEAST", "number")}
    assert names <= lost_parts(firm, [], RUN)


def test_what_other_scripts_use_is_named_part_by_part(firm, tmp_path):
    folder = tmp_path / "scripts"
    folder.mkdir()
    (folder / "job.py").write_text(
        "import json\nfrom firm import engine, start as begin\n"
        "from firm.old import Rows\nimport firm.plain\n"
        "def job(x: Rows): return json.dumps(engine.speed().real + begin.run())\n"
        "print(firm.plain.number())\n",
        encoding="utf8",
    )
    assert used(folder, firm) == {
        "firm.engine": {"speed"},
        "firm.start": {"run"},
        "firm.old": {"Rows"},
        "firm.plain": {"number"},
    }


def test_a_function_that_nobody_calls_is_found(tmp_path):
    (tmp_path / "a.py").write_text(
        """
from pydantic import BaseModel, model_validator
def used():
    return 1
def forgotten():
    return used()
class Row(BaseModel):
    field: int
    @model_validator(mode="after")
    def check(self):
        return self
    def lonely(self):
        return self.field
Row(field=1)
""",
        encoding="utf8",
    )
    assert uncalled(tmp_path).keys() == {"forgotten", "lonely"}


def test_a_page_without_a_link_is_found(tmp_path):
    pages = {
        "README.md": "[a](docs/a.md#part) [web](https://x.org/docs/c.md)",
        "docs/a.md": "[b](b.md) [home](../README.md)",
        "docs/b.md": "[a](a.md)",
        # Its own links do not save it.
        "docs/c.md": "[a](a.md)",
    }
    (tmp_path / "docs").mkdir()
    for name, text in pages.items():
        (tmp_path / name).write_text(text, encoding="utf8")
    assert lost_pages(tmp_path) == {"docs/c.md"}


def test_a_setting_that_only_a_guide_or_a_test_names_is_found():
    files = {
        "config/universe.yaml": "",
        "config/read.yaml": "",
        "scripts/check.py": "",
        "scripts/forgotten.py": "scripts/forgotten.py",
        "scripts/helper.py": "",
        "scripts/start.py": "from helper import ask",
        "docs/old.md": "config/universe.yaml, scripts/check.py and scripts/start.py",
        "src/a.py": "open('config/read.yaml')",
        "tests/test_a.py": "config/universe.yaml scripts/forgotten.py",
        "README.md": "",
        ".github/workflows/ci.yml": "",
    }
    assert lost_files(files) == {"config/universe.yaml", "scripts/forgotten.py"}
