# Archer

[![CI](https://github.com/danieldiazde/archer/actions/workflows/ci.yml/badge.svg)](https://github.com/danieldiazde/archer/actions/workflows/ci.yml)

Archer looks for an edge in US stocks, by itself. Ideas are tested on past data after costs. Forecasts are written down before the market opens, so nobody can change them afterwards. It has two arms, statistics and AI, and the AI has to beat a simple rule to earn its place.

**Paper only.** Nothing here places an order or handles real money. No idea is proven yet.

## Where it stands

Every idea counts as an attempt, also the failed ones. The [full list](docs/decisions/0015-stopping-rule.md#attempts-so-far) has the dates and numbers.

| Idea | Result |
| --- | --- |
| [Buy after strong earnings](docs/studies/earnings-drift.md) | Failed. It earned nothing, even before costs |
| [Avoid stocks that jump without company news](docs/studies/crowd-jumps.md) | Passed once, and [not in 1,000 other companies](docs/studies/crowd-jumps-revision.md) |
| [Avoid companies that report late](docs/studies/late-filings-fair.md) | Real since 2015: 3.55% worse than similar stocks in three months. Not repeated in 2004 to 2014, so nothing is built on it |
| [Sell under 100 shares into small buyback offers](docs/studies/small-offers.md) | Too rare to matter: 17 offers in twelve years |
| [Let the AI pick stocks from releases it has never seen](docs/studies/unseen-releases.md) | The first of two seasons gave no clear answer |
| [The same picks, bought at the first open after the release](docs/studies/unseen-first-open.md) | Decided in January 2027 by the second season |
| [Judge a stock by the kind of report its company files](docs/studies/filing-sweep.md) | One of 27 kinds looked useful from 2004 to 2014. It did not repeat after 2015 |
| [Follow world news to the companies that sell there](docs/studies/foreign-sales.md) | No clear answer: a gap of 0.29% in a month before costs, which may be luck, and a loss after them |
| [Follow a stock when the companies most like it have just moved](docs/studies/similar-companies.md) | Not run yet. The likeness comes from how companies describe their own business |
| [Stay away from the companies most like one that has just gone public](docs/studies/new-rivals.md) | Planned. It uses the same map |
| [Avoid companies that rewrite their reports](docs/studies/report-changes.md) | No sign of it in 58,294 reports: those that changed least did 0.18% worse after costs |

If no idea survives its costs by December 31, 2027, Archer [gives up the goal of making money](docs/decisions/0015-stopping-rule.md) and stays a research project.

## What runs by itself

A private repository starts these on GitHub's servers and keeps the results.

| What | How often |
| --- | --- |
| [Forecasts](docs/forecast-log.md) for six funds, warnings after unusual jumps, late reports and earnings releases read by the AI | Every night the market was open |
| A [gauge](docs/gauge.md) of how far the market could fall in a day, a week and a month | Every night |
| A search for [small buyback offers](docs/studies/small-offers.md) and for [companies that go public](docs/listings.md) | Every night |
| A [score](docs/stock-score.md) for every US company that trades enough, more than 2,000, and a [paper portfolio](docs/paper-portfolio.md) of the best 40 | Every four weeks |
| A [briefing](docs/ideas.md) of facts that could raise a new question | Every week |
| [Studies](docs/building.md) that wait for their turn | Until they are done |

## Find your way

| If you want to… | Start here |
| --- | --- |
| See what is next and why | [Roadmap](docs/roadmap.md) · [Vision](docs/vision.md) |
| Understand how the parts fit together | [Architecture](docs/architecture.md) · [Decisions](docs/decisions/README.md) |
| See how an idea becomes a result, and how it is judged | [Ideas](docs/ideas.md) · [How Archer builds](docs/building.md) · [Tests from a form](docs/test-forms.md) · [Common test](docs/bench.md) · [Exam for research agents](docs/exam.md) · [Research principles](docs/research-principles.md) |
| See what is known about each company | [Company table](docs/company-table.md) |
| See how Archer finds its own mistakes | [Verification](docs/verification.md) |
| Look up the work from before December 2026 | [Earlier work](docs/earlier-work.md) |
| Work on the code | [Contributing](CONTRIBUTING.md) · [Working instructions](AGENTS.md) · [Change log](CHANGELOG.md) |

## Run it locally

Install [uv](https://docs.astral.sh/uv/) and run from the repository root. The tests need no account and no key.

```sh
uv sync --locked --all-extras --dev
uv run --frozen pytest -q -n auto --dist loadfile
```

Each guide shows the commands for its own part. Keep private data outside Git.
