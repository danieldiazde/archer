# 0020 · Keep only what runs

Accepted · December 26, 2026 · [Decision log](README.md)

## Context

The owner opened `config/universe.yaml` and found a "universe" of four symbols, while the stock score covers more than 2,000 companies. The file belonged to the July study, and nothing had read it for weeks. A count showed that 27 of 104 modules, about 4,800 of 20,300 lines, were reached by nothing that runs. Another 2,900 lines stayed alive because a new module borrowed one small function from them.

Old code misleads. A reader cannot tell which of two portfolio engines counts, every test run takes longer, and a change has to keep things working that nobody uses.

## Alternatives

- **Move old code into a folder called `archive`.** It still has to be installed, tested and explained.
- **Keep it, and mark it as old.** That is what the guides did, and it did not help.
- **Ask an assistant to look for dead code now and then.** Useful for questions of judgment, but it finds something else each time and can miss a week.

## Decision

Archer contains only what runs: what the private runner starts, what a person starts by hand, and what a registered study needs. Everything else is removed. Git keeps every version, and [earlier work](../earlier-work.md) keeps the results, each with a link to the version that produced it.

A [test](../../tests/test_health.py) checks this on every push. It starts from the list `[tool.archer]` in `pyproject.toml` and follows the code, function by function. It fails if a module or function is not reached, a package is not imported, or a guide, script or setting is not named anywhere. The runner's tests compare the list with its scripts, so the list cannot go stale unnoticed.

The code of a finished study stays while a later study or a nightly job uses parts of it. Then its page keeps the link to the version that ran it.

## Consequences and review

Records [0002](0002-policies.md), [0003](0003-har.md), [0004](0004-risk.md), [0006](0006-registration.md), [0007](0007-economics.md) and [0010](0010-revisions.md) describe code that is gone. Their reasons can still help. Attempts are counted in one place now, the list in [0015](0015-stopping-rule.md#attempts-so-far).

The test cannot see code that runs but is no longer worth running. That needs a person, or a review from time to time. Look at this again if the list of exceptions in `pyproject.toml` (`[tool.archer.called]`) grows past ten names.
