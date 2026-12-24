# The company table

One row for every US company that Archer could trade, with its prices and its reported figures **as they were known on one day**. The [stock score](stock-score.md) ranks these rows, and the AI arm will later. The table itself recommends nothing.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.companies runs/companies/2026-12
```

Use a new folder for every table. A run that stops continues where it was. The first run can take an hour, because the SEC limits the speed. It needs no key and costs nothing. Results go to `table.csv`.

## Who is in it

| Step | Rule |
| --- | --- |
| Listed | On the SEC's list with a NYSE, Nasdaq or Cboe ticker |
| Traded | At least $2 million a day in the usual session, over the last 63 sessions. All 63 must have complete prices that are [not broken](studies/crowd-jumps-revision.md) |
| Reporting | A 10-K or 10-Q whose period ended in the last 270 days. This leaves out funds and foreign companies that use other forms |

The report counts how many companies each step leaves out.

## What it holds

| Columns | Meaning |
| --- | --- |
| `group`, `usual_dollars` | Trading group of the [earnings study](studies/earnings-drift.md) and the median dollars traded a day |
| `market_cap` | Shares outstanding times the closing price |
| `month_return`, `year_return` | Last 21 sessions, and the 231 sessions before them |
| `volatility` | Daily, over the last 252 sessions |
| `revenue`, `gross_profit`, `net_income`, `operating_cash` | Total of the last twelve reported months |
| `assets`, `equity` | At the end of the newest reported period |
| `revenue_before`, `assets_before` | The same, one year earlier |
| `period_end`, `filed` | End of the newest period, and the last filing date behind the row |

## How it avoids hindsight

- The table describes the day before the last session, because the newest closes can still be blank.
- The SEC stores each number with its filing date. A number counts only if it was **filed before that day**. If a company later corrects a period, the old number stays in older tables.
- All reported figures of a row belong to one period. If one is missing for that period, it stays empty.
- Quarterly reports give totals since the start of the fiscal year. The last twelve months are the last full year, plus the newest months, minus the same months a year before.

## Known limits

- **Names differ between companies.** The table tries a few names for each figure, the broadest first. Banks and insurers often have no usable revenue or gross profit. Compare them only with each other.
- **Share counts are the weakest part.** Companies with several classes of shares can lack a total. If two counts differ by more than five times, or the result is impossible given the trading or the books, the market value stays empty. Foreign companies whose US shares stand for several ordinary ones can still be wrong.
- It lists companies that trade today. Old tables built from it would miss those that failed.

## State

Built and tested on invented companies. Not yet run on real ones.
