# Core allocation study and paper comparison

Does moving weak positions to cash improve the return on our six-ETF portfolio after trading costs? If we use that rule, how often should we review it?

## Start here

Run from the repository root. Each command needs access to Yahoo Finance through yfinance. Keep the data and SQLite files private under the ignored `runs/` directory.

```sh
uv run --frozen python -m archer.core runs/core study
uv run --frozen python -m archer.core runs/core forward
```

The two commands work independently.

- Run `study` once in a fresh directory. It checks the full core profile, saves the data in `core_snapshot/`, registers all three plans in `experiments.sqlite` before scoring any of them, then writes results to `runs/<experiment>/` inside that directory. Use a new directory for a replication and keep the original evidence.
- Run `forward` after each NYSE close once the bars are available and before the next opening bell. Keep the same directory across sessions. This command reads the latest completed session, settles the preceding paper decisions using that session's open, marks positions at the close and locks the next decisions. At initiation there are no fills. Each of five independent books starts with USD 1,000 in simulated cash.
- Inspect `core.sqlite`, table `closes`. Each row stores a JSON record and its SHA-256 digest. The record includes the last 253 sessions of inputs, views, orders, fills, balances and lock time. A repeat on the same session returns the existing record. A missed session, late new decision, or changed schedule or costs stops the run. [Vendor revisions](#when-the-vendor-changes-a-recorded-bar) in overlapping bars are logged or held for review. If continuity is lost, preserve the old record and start a separate series with the gap disclosed.
- Keep the code version fixed within a series. Local timestamps and digests help audit mistakes. They cannot independently prove when a decision was made. No scheduler, broker or order routing is installed.

## When the vendor changes a recorded bar

Each run compares the downloaded history with the bars saved at the previous close. Sizes below are relative to the recorded close. The limit is `LIMIT_BP` in [revisions.py](../src/archer/revisions.py).

| Change | What happens |
| --- | --- |
| Up to 0.0001% | Treated as number formatting. Continue without a log entry. |
| Price change up to 0.10% | Continue. Save the old and new values under `revisions`. |
| Larger price change, or any distribution change | Stop without recording. Print every change and a token. |
| Rescaled history, or a split, membership or session change | Stop. It cannot be accepted because recorded shares may no longer match. |

To accept a held revision, check the printed values against a second source and rerun before the next open.

```sh
uv run --frozen python -m archer.core runs/core forward --accept TOKEN
```

The token covers only the values shown. A different download needs another review. Earlier decisions, fills and balances are never rewritten. New signals use the revised history. A late distribution pays each book for the shares it held going into that date. The cash arrives at the current session, so a book that rebalanced in between can differ from one with a timely report. The payment appears under `late_distributions_usd`.

## What the first study tested

The fixed core includes DBC, EEM, EFA, GLD, IEF and SPY. Buy-and-hold starts with equal weights and drifts. The equal-weight control rebalances every 21 exchange sessions. On each review the trend rule assigns each ETF one sixth of the portfolio if its trailing 252-session total return is positive. Otherwise that share stays in cash. Shorter intervals use the same signal and a separate book. Between reviews positions drift.

The primary test compares trend every 21 sessions with equal weights every 21 sessions. Two secondary tests each compare a faster trend schedule with trend every 21 sessions. Each plan requires positive incremental cumulative return after costs and checks the candidate against a 20% maximum drawdown budget. This budget is an evaluation threshold. Future losses can exceed it.

We used 2015–2016 for warm-up and measured 2,262 sessions from the first simulated fill on January 3, 2017 through the close on December 31, 2025. Results exclude 2026 returns. The basket and liquidity screen reflect information available in December 2026, so this is historical development evidence with selection risk. Data vendors may revise history. The normalized bar digest for the first run was `ae53088e8d67ec0e7386a80c892c458f205e7654f12368f9ea4e5563165e419f`.

The simulator uses fractional positions at the next open, credits distributions, and charges 0.10% of each purchase or sale. Base cash earns zero. The USD study starts at 10,000. Annualized returns compound from the starting mark on December 30, 2016. Drawdown measures the worst decline from a previous peak at daily closes. There is no final liquidation, tax, FX or operating bill in these results. The registry's MXN scenario uses 20,000 pesos, flat FX at 20 and a zero outside yield purely to check scaling.

| Rule | Net total | Annualized | Worst decline | Total at zero cost | Total at 0.30% cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Buy and hold | 123.51% | 9.35% | 20.22% | 123.73% | 123.07% |
| Equal every 21 sessions | 126.16% | 9.49% | 21.61% | 126.97% | 124.54% |
| Trend every 21 sessions | 68.90% | 6.00% | 16.95% | 71.39% | 64.05% |
| Trend every 5 sessions | 75.28% | 6.43% | 12.29% | 79.60% | 66.94% |
| Trend daily | 73.60% | 6.32% | 12.05% | 83.00% | 56.22% |

The primary hypothesis failed. Trend every 21 sessions trailed equal weights by 57.25 percentage points before rounding the table entries. Faster reviews helped relative to slow trend at the base cost. Daily trend traded 66.5 times initial capital over the study versus 29.8 times for five-session reviews. Costs reversed their ranking. These comparisons share a single history.

## Exploratory checks after inspecting results

A simple allocation of 10% per ETF and 40% cash, reset every 21 sessions, returned 65.09% with a 13.22% drawdown. Five-session trend earned more with a smaller observed drawdown. This comparison cannot isolate timing skill because the exposures differ.

Giving idle cash a hypothetical 4% effective annual yield, accrued over calendar days, lifted the fixed allocation to 90.13%, five-session trend to 97.37% and equal weights to 126.32%. These two follow-ups are separate from the registered tests. A useful next test would match risk using only prior data and use a dated, attainable cash yield. No strategy has been approved for live use.
