# Contributing to Archer

Use the [operating modes and failure rules](AGENTS.md) to distinguish code changes, registered studies and writes to a log. Keep tool-specific instruction files pointed at the same manual.

## Set up and verify

Use [uv](https://docs.astral.sh/uv/) from the repository root. Archer needs Python 3.14. Your machine and CI both take the version from `.python-version`. Respect it and `uv.lock`.

```sh
uv sync --locked --all-extras --dev
uv run --frozen ruff check .
uv run --frozen pytest -q
```

The tests take a while on one core. Add `-n auto --dist loadfile` to use all of them, as CI does.

To enable the local checks, install pre-commit as an isolated tool and run the following commands from your checkout.

```sh
uv tool install pre-commit==4.7.0
pre-commit install
pre-commit run --all-files
```

The local hooks run the project's locked Ruff and check documentation links. CI independently runs lint and the full test suite. For a one-off check without installing hooks, run `uvx pre-commit==4.7.0 run --all-files`.

Tests and synthetic examples use no paid credentials. Commands that ask the SEC or the AI provider need the variables listed in [.env.example](.env.example). Supply them through the process environment. Copying the template alone does not load them. Never commit real values, broker credentials, proprietary data, account balances or private run directories.

## One change at a time

1. Read the [handoff](docs/roadmap.md). Start from an updated main branch and create a short topic branch such as `research/cash-returns`. State the hypothesis for research changes. Discuss consequential design choices before committing to them.
2. Reuse the existing contract or explain the limitation. Keep code typed and changes narrow. Exercise failure paths and add regression cases. For accounting changes, work a tiny example out by hand. For timing changes, test unavailable inputs and boundary sessions.
3. For experiments, follow the [protocol](docs/research-principles.md). A study of stocks starts from the [plan template](docs/studies/template.md). [How Archer builds](docs/building.md) shows which steps a change needs. Record the plan, history and evidence. Disclose data limitations and whether an analysis followed inspection of results. A code merge never promotes an investment strategy.
4. Inspect `git diff --cached` and run `git diff --cached --check`. Keep private state and unrelated files out of the commit. Use neutral names and authorized identities. Omit all assistant signatures, generated-by labels, credits and co-author trailers from work products and publication metadata. Preserve real human attribution.
5. Keep one open pull request per change. Fetch the latest refs and confirm the PR is still open before pushing follow-ups. Include evidence, limitations and rollback steps when applicable. Confirm the intended head, base and passing CI before merging. Prefer a squash merge for a single coherent change.

## Repository health and branch cleanup

Review the diff for redundant comments, abandoned experiments in source files, unused dependencies, debug output and generated files. Keep comments that explain constraints a future change could violate. Remove obsolete code when replacing it after checking callers, tests and frozen study requirements. Keep every attempt on [the list](docs/decisions/0015-stopping-rule.md#attempts-so-far). The [health test](tests/test_health.py) finds what nothing uses any more.

- Keep one short-lived topic branch per change. Check existing branches and open PRs before creating a new one. Push follow-ups to the same open PR. Start new work from current main.
- After merging, confirm the PR was merged into main, its merge commit is in main and the branch tip still equals the reviewed head. Check for dependent PRs, protection, active worktrees and local changes. A squash merge can give main a different commit ID.
- Clean up authorized, inactive branches promptly. Use a deletion guarded by the verified tip to avoid racing another push. Switch off the branch before local cleanup. Never bulk-delete by prefix or age, force-delete uncertain work, or remove main, protected branches, tags or active work. If authority or status is unclear, leave the branch intact and report why.
- Refresh remote tracking refs and verify the final branch list. Pruning stale tracking refs alone leaves branches on the server.

## Keep the project resumable

| When this changes | Update in the same pull request |
| --- | --- |
| Investment mandate or long-term aim | [Vision](docs/vision.md) |
| Current capability, result, priority or blocker | [Roadmap](docs/roadmap.md) with dated evidence and the next verifiable step |
| Interface, workflow or operating assumption | [Architecture](docs/architecture.md), affected guides and examples |
| Material decision or reversal | [Decision log](docs/decisions/README.md) with alternatives and reconsideration criteria |
| Notable delivered behavior | [Change log](CHANGELOG.md) under Unreleased |
| Development workflow | This guide and [working instructions](AGENTS.md) |

Keep public reports reproducible and free of private data. Reference issue or experiment IDs rather than copying conversations. A finding that rules out a direction deserves as much care as a positive result.

## Releases

Use [Semantic Versioning](https://semver.org/spec/v2.0.0.html) for software. The supported surface is the documented commands, with their inputs and output formats, and the functions that the private runner uses. The 0.x line is in initial development. Document incompatible changes and migration steps explicitly. Preserve access to existing journals or provide a tested migration.

Curate **Added**, **Changed**, **Deprecated**, **Removed**, **Fixed** and **Security** as needed. At release, move Unreleased entries to a dated version, update comparison links, align package metadata and lockfile, verify tests and build the wheel, then tag the reviewed revision. Preserve historical tags. Use separate identifiers for software releases, strategy definitions and individual experiments.
