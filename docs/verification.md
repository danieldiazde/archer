# How Archer checks itself

Tests show that code handles the cases someone imagined. Archer also checks whether those tests would notice a bug, and whether anything still uses the code. This guide says which checks exist, what the owner reads and what to do when a bug escapes.

## The checks

| Check | What it answers | When it runs |
| --- | --- | --- |
| Lint and the full test suite | Does known behavior still hold? | Every push and pull request |
| Generated cases for the [paper portfolio](../tests/test_holdings.py) and the [reported figures](../tests/test_companies.py) | Do purchases, costs and sums agree with a second calculation, for cases nobody wrote by hand? | Every push with fixed cases, weekly with fresh ones |
| [Health](../tests/test_health.py) | Does anything still use each module, function, package, script and guide? | Every push |
| [Planted bugs](../scripts/planted_bugs.py) | Would a test fail if a known kind of bug came back? | Weekly, and on pull requests that change money code |
| [List of planted bugs](../tests/test_planted_bugs.py) | Does every entry still fit the code? | Every push |

```sh
uv run --frozen pytest -q tests/test_health.py
uv run --frozen pytest -q tests/test_holdings.py tests/test_companies.py --hypothesis-profile=explore
uv run --frozen python scripts/planted_bugs.py
uv run --frozen python scripts/planted_bugs.py --list
```

The planted-bug script works on temporary copies and never edits the checkout. A miss means the tests have a gap. The code itself may be fine. Each bug names the test file that should notice it, and the whole suite runs only if that file does not. The full run takes about half an hour.

The second calculation must stay independent. Do not import the code under test into it, or adjust it to match a new result without a hand-worked example.

## What the owner reads

| Change | Owner's part |
| --- | --- |
| Documentation, formatting, tests that only add cases | Skim the summary |
| Ordinary code with passing checks | Read the summary and any exceptions |
| The paper portfolio (`forecasts/holdings.py`) and paid calls (`reader/calls.py`, `reader/errand.py`) | Read the code and be able to explain it |
| Limits, evaluation rules, the second calculation, removing or weakening a check | Approve explicitly |

The author of a change should not be its only reviewer. Ask a separate reviewer to look for a counterexample, starting from the goal and the diff.

## When a bug escapes

1. Stop the affected work and keep the inputs. Follow the [failure rules](../AGENTS.md).
2. Write a test that fails because of the bug.
3. Fix the code and confirm that the test passes.
4. Add the bug to the planted-bug script so that the test cannot quietly stop working.
5. Add a row below. Say why the existing checks missed it.

| Date | What escaped | Why it was missed | What catches it now |
| --- | --- | --- | --- |
| 2026-12-21 | No bug reached a paper book. Planted bugs showed gaps around the opening deadline, review schedules, research verdicts and vendor revisions. | Tests used the runner's own settings as the expected answer, or stayed far from the limits. | Explicit schedules and boundary cases. That code [is gone](decisions/0020-only-what-runs.md) since December 26, 2026 |
| 2026-12-24 | The first real company table held wrong market values and lacked every company on the new Texas Stock Exchange. | Invented companies had clean share counts and only the exchanges we knew. | [Published market values](company-table.md) that every table is compared with, and cases in [test_companies.py](../tests/test_companies.py) |
| 2026-12-24 | The planted-bug run was cut off by its time limit on a pull request, and one entry no longer fitted the code. | Nothing looked at the list between full runs. | [test_planted_bugs.py](../tests/test_planted_bugs.py), and a named test file for every bug |
| 2026-12-25 | The first [study of late reports](studies/late-filings.md#result) passed against companies that are large today, and so had done well. It was reported as a pass for some hours. | Every check looked at the code. Nobody asked how both sides of the comparison had been chosen. | A part of the [plan template](studies/template.md) about both sides, the first question of [every review](building.md#what-a-reviewer-asks), and [test_studies.py](../tests/test_studies.py) |
| 2026-12-26 | The AI reader refused nearly half of its real replies, because they said null in a shorter form than expected. 696 of 2,597 releases were left without an answer. No result was affected: the [study](studies/unseen-releases.md#plan) measures nothing below 80% of answers. | Invented replies always had the full form, and only one real release had been read before the study. | The real form of a reply in [test_reader.py](../tests/test_reader.py), and a whole study with such replies in [test_unseen.py](../tests/test_unseen.py) |

## Keep it healthy

Old code misleads. In December 2026 the owner found a list of four symbols called "universe", while the stock score covers more than 2,000 companies. Nothing had used that list for weeks, and no check could tell, because its own tests still passed.

So the health test starts from what really starts: the list `[tool.archer]` in [pyproject.toml](../pyproject.toml). It names the commands, and each function that the private runner uses. From there the test follows the code, function by function. Tests do not count as users.

| It fails when | What to do |
| --- | --- |
| No start leads to a function, class, constant or module, or a method's name appears nowhere else ([Vulture](https://github.com/jendrikseipp/vulture) looks for these) | Remove it, or name it in the list with its reason |
| A package is installed and never imported, or the other way round ([deptry](https://deptry.com/)) | Remove or add it in `pyproject.toml` |
| A guide, script or setting is not named anywhere | Link it or remove it |
| A name in the list is no longer needed | Take it off the list |
| A function becomes more tangled than the worst one today (Ruff, `C901`) | Split it. Lower the limit when the worst one gets simpler |

It misses a method that shares its name with a living one, and a parameter that nobody passes. It cannot tell whether a part is still worth running, whether two parts do the same job, or whether a guide is out of date. That takes a reader.

## What this cannot show

- The planted list contains bugs we already know about, so a perfect score is expected. It protects against losing coverage and does not estimate how many unknown bugs would be caught.
- On December 21, 2026, two batches of random small edits to eight modules, most of them removed since, gave a rough outside check. The first caught 27 of 30 and led to three new tests. A second, different batch caught 26 of 29 usable edits. The three misses were two input limits and one rounding tie. These were small samples of simple edits.
- A wrong goal passes every check. Neither a passing suite nor a profitable result shows that a strategy is sound.
- Live data and alerts are not covered here. The scheduled runs have their own tests, and a check on real companies, in the [private repository](decisions/0014-forecast-host.md).
