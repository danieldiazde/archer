# Archer

[![CI](https://github.com/danieldiazde/archer/actions/workflows/ci.yml/badge.svg)](https://github.com/danieldiazde/archer/actions/workflows/ci.yml)

Archer is a quantitative investment research platform for an individual investor. It asks whether a change leaves more wealth after costs than the best practical alternative at comparable risk. The long-term goal is a system that can propose, test and improve its own investment process under explicit limits.

**Paper only.** Historical studies and on-demand paper decisions work today. No unattended service, live broker or AI portfolio manager is active.

## Pick up the project

Start with the [roadmap and handoff](docs/roadmap.md). It identifies the last result, the open decision and what a fresh checkout cannot restore. Read the [vision](docs/vision.md) for the investment mandate and long-term direction.

| If you want to… | Start here |
| --- | --- |
| Understand how a decision reaches the ledger | [Architecture](docs/architecture.md) · [Decision records](docs/decisions/README.md) |
| Evaluate an idea before spending money | [Research principles and feature review](docs/research-principles.md) · [Registry](docs/experiments.md) |
| Inspect historical evidence | [Core ETF study](docs/core.md) · [Frozen volatility study](docs/forecast.md) · [Synthetic research benchmark](docs/research-benchmark.md) |
| See how changes are checked | [Verification](docs/verification.md) |
| Compare forecasting ideas as they happen | [Forecast log](docs/forecast-log.md) |
| See what is known about each company | [Company table](docs/company-table.md) |
| See how stocks are ranked, and what a small paper portfolio does with it | [Stock score](docs/stock-score.md) · [Paper portfolio](docs/paper-portfolio.md) |
| See how an idea becomes a result, and how it is judged | [How Archer builds](docs/building.md) · [Common test](docs/bench.md) |
| Follow the studies | [AI on unseen releases](docs/studies/unseen-releases.md) and [the same at the first open](docs/studies/unseen-first-open.md), [small buyback offers](docs/studies/small-offers.md), [rewritten reports](docs/studies/report-changes.md), [late notices](docs/studies/late-filings.md) and their [fair repeat](docs/studies/late-filings-fair.md), [earnings drift](docs/studies/earnings-drift.md), [crowd jumps](docs/studies/crowd-jumps.md) and [chief executive departures](docs/studies/ceo-departures.md) |
| Work on the code | [Contributing](CONTRIBUTING.md) · [Working instructions](AGENTS.md) · [Change log](CHANGELOG.md) |

## Run locally

Install [uv](https://docs.astral.sh/uv/) and run from the repository root. The tests and synthetic demo require no provider credentials.

```sh
uv sync --locked --all-extras --dev
uv run --frozen pytest -q
uv run --frozen python scripts/demo_inspector.py
```

Open `runs/Archer-Inspector.html` locally. The demo uses invented prices and refuses to overwrite an existing export. The [core guide](docs/core.md) covers real historical inputs and the separate paper runner. Keep private data and checkpoints outside Git.

## One result worth remembering

In the [2017–2025 development study](docs/core.md), equal weighting earned 9.49% annualized with a 21.61% worst decline. Five-session trend earned 6.43% with a 12.29% decline. Trading costs reversed the ranking of daily and five-session trend. The current basket was selected with hindsight. These observations motivate a risk-matched comparison and do not establish future profitability.
