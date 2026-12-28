# The forecast log

Every idea in Archer, from a formula or an analyst reading news, ends as a number locked before the outcome is known. This log keeps those numbers and scores them. It places no trades, not even simulated ones.

## Run it

```sh
uv run --frozen python -m archer.forecasts runs/forecasts run
uv run --frozen python -m archer.forecasts runs/forecasts score har@1 log_har_vix@1
uv run --frozen python -m archer.forecasts runs/forecasts score drift@1 momentum@1 --target return
```

Run it after the New York close and before the next open. It needs Yahoo Finance. Repeating a run is safe. The command exits with an error when anything is incomplete, so a scheduler can raise an alert. Keep the directory private.

The official record runs on a schedule in a [private repository](decisions/0014-forecast-host.md). Use a separate directory for anything you run by hand.

## What it asks

A daily question names an asset, a horizon, a session and one of two targets.

| Target | Definition | Why |
| --- | --- | --- |
| `variance` | Mean daily variance over the following sessions, overnight gaps included | How much to risk |
| `return` | Log total return from the **next open** to the last close | What to own, avoid or short |

The return starts at the next open because that is the first price anyone could trade after the forecast. If news moves a stock overnight, the jump earns no credit.

## Who answers

An arm is one way of answering, with a version. Change the version whenever its answers would change. Old rows stay, and both versions can run side by side.

| Arm | Target | Method |
| --- | --- | --- |
| `naive` | variance | Average of the last 22 sessions |
| `har` | variance | The original HAR regression |
| `log_har` | variance | HAR in logarithms with a level correction |
| `log_har_vix` | variance | The same, plus the VIX. The current baseline for SPY ([decision 0013](decisions/0013-risk-baseline.md)) |
| `drift` | return | Average past return. The bar for any directional idea |
| `momentum` | return | Regression on the past year's return, scaled by its volatility |

`momentum` is a first challenger with no evidence behind it yet. The VIX describes the S&P 500, so its value for the other five ETFs is an open question that this log will answer.

The [market gauge](gauge.md) turns the `log_har_vix` forecasts of SPY into the chance of a large fall.

An analyst that reads filings or news is another arm, as described below. It can abstain. Its `evidence` field lists the documents it used, and `cost_usd` records what the answer cost.

## When the newest close is missing

For hours after the close, Yahoo can send the finished day without its closing price. The run then uses the closing quote, but only if it was made within an hour after the close and lies inside the day's range. Such forecasts carry the evidence `closing-quote`. If there is no valid quote, the forecast fails and is tried again before the open.

## Earnings releases

A separate log asks one question per release: **how will this company do over the next month, compared with the others that reported?**

```sh
export SEC_CONTACT="Your Name you@example.com" ANTHROPIC_API_KEY="..."
uv run --frozen python -m archer.forecasts runs/earnings earnings
uv run --frozen python -m archer.forecasts runs/earnings rank surprise@1 ai_checklist@SERIES
```

| Arm | Answer |
| --- | --- |
| `surprise` | How unusual the price reaction was. The rule from the [earnings study](studies/earnings-drift.md) |
| `ai_checklist` | Average of the [reader's](decisions/0016-release-reader.md) twelve scores |
| `ai_direct` | The reader's single overall answer |
| `rule_and_ai` | Half the surprise, limited to three times its usual size, and half the checklist |

The target is `rank`: only the order of the answers matters. The outcome is the return from the next open to the close 21 sessions later, minus SPY.

- **Companies.** The first run fixes a list of 1,000 and saves it. The list does not change afterwards.
- **Timing.** A release is answered after the two sessions around its filing, at the same moment as in the historical study. Live and historical code are the same.
- **Failures.** The rule is recorded even if the AI fails. Failed answers can be filled in until the open. A release that cannot be read is an abstention.
- **Score.** Companies are ranked within a quarter and among stocks with similar trading costs. The report shows the rank correlation, and what the top fifth earned over the group after costs. It counts only releases that both arms answered, and gives no range before six months of outcomes.
- **Cases.** Every reading is saved with its answers and quotes. These are the cases a later version with memory could look up.

## Crowd warnings

A third log looks every night for the event of the [crowd study](studies/crowd-jumps.md): a large jump on heavy trading. If no Form 8-K explains it, the log predicts that the stock will do worse than similar ones over the next 21 sessions. Jumps that have a filing are logged too, as a comparison.

| Field | Meaning |
| --- | --- |
| Target `peers` | Return from the next open to the last close, minus the average of the other stocks that trade similar amounts |
| Value of a warning | −1.48%, the average of the first study |
| Value of an explained jump | 0 |

It uses the study's own code for the event and the outcome. It asks the SEC only about stocks that jumped, and needs no model. Outcomes are settled a day late, because the newest prices can be blank. The list of companies comes from the studies. Version 2 leaves out [broken prices](studies/crowd-jumps-revision.md#the-rule).

A warning is a forecast on paper. Nothing acts on it.

## Late reports

A company that cannot file its annual or quarterly report on time must say so in a Form NT 10-K or NT 10-Q. The [first study](studies/late-filings.md) found that such stocks did worse for three months, but its comparison was unfair. The [fair study](studies/late-filings-fair.md#result) found a loss of 3.55% since 2015 and no reliable one before. Every look back misses companies that failed, because free price data forgets them. A log kept from now on writes each case down before anyone knows what happens.

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.forecasts runs/late late --table 2026-12-23=path/to/table.csv
```

Each `--table` names a [company table](company-table.md) and the day it was made for. Without one, the run only logs new cases.

| Question | Answer |
| --- | --- |
| What is asked? | Target `similar`: what will the stock earn over 63 sessions (about three months), from the next open, beyond similar stocks? The value is always -3%. That is the loss of the first study, 4.7%, minus the 1.5% that its unfair comparison can explain at most, rounded |
| Which notices? | The first one of a company in 365 days, at most 5 sessions old. Funds, companies without a ticker and stocks that trade less than $2 million a day are left out. Of two companies with one ticker, the first on the SEC's list keeps it |
| When is the stock bought? | At the next open. A case seen on the day of the notice is bought exactly when the study buys. A later one is marked with the number of sessions it `waited` |
| How is a case compared? | With the companies of the newest table from on or before the day of the case. The method is that of the fair study: [similar stocks](bench.md#comparing-with-similar-stocks) by industry, trend, last month, risk and size of trading, then the average of the same trading group |
| What if the ticker changes? | The company number at the SEC stays. Each night looks up the ticker that the number has now, and asks for the old one too. After a change, prices count only if they still give the last noted return. If neither ticker does, the stock counts as gone |
| What if the stock disappears? | Each run notes how every open case has done. After 5 sessions without a price at the end, seen on two different nights, the last note counts, and the money waits in cash. A stock that has prices but not its first one waits 60 sessions. A case that never had a price counts as lost after 60 sessions |
| What if something fails? | A case that cannot be decided is tried again for 5 sessions. Every first notice filed since the log began ends up logged, left out with a reason, or waiting. If more than 10% of a table's companies have no prices, nothing is settled with that table |

Limits:

- The first study saw 45 such notices a year on average, and about 60 since 2021. It takes years before this log can prove anything alone.
- A similar stock that leaves the market during the 63 sessions drops out of the comparison. Such stocks often did badly, so the others can look too good, and the loss too large.
- If the only table is later than a case, it holds only companies that were still there.

Nothing acts on these forecasts.

## Stock scores

A fourth log holds the [stock score](stock-score.md) of every company, every four weeks. Its target is `rank` with 20 sessions. The AI arm will later answer the same questions.

## How scoring works

- Only questions that both arms answered count. Coverage is printed beside the score, so skipping hard days is visible.
- Assets move together. Losses are averaged within a session before testing across sessions.
- Variance uses QLIKE. Return uses squared error. Lower is better.
- No p-value appears before 60 sessions, or four times the horizon if that is longer. A p-value covers one planned comparison. It does not correct for trying many arms.

Expect this to take time. In the 2004–2018 history, `log_har_vix` beat `har` by 13% on next-day forecasts, and a difference that size would need roughly 230 sessions to reach a t-statistic of 2 on one index. An 80% chance of detecting it would take about 450. More assets help, though less than their number suggests.

A better forecast is not yet a better portfolio. Nothing here sizes a position.

## When something goes wrong

| Event | Result |
| --- | --- |
| A session is missed | A visible gap. The next run continues |
| One asset has bad data | Its answers are logged as failed. The others continue. A retry before the open can fill them in |
| The run is late | Outcomes are settled. No forecast is recorded |
| Yahoo revises old prices | Later fits use the revised history. Recorded forecasts and outcomes stay. Each row keeps the latest prices it saw |
| The file is edited | Reading it fails. Restore a backup |

Rows are chained by digest, which exposes edits inside the file. It cannot prove when a row was written. That needs a copy with independent timestamps.
