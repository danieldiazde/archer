# Comparing paper portfolios

Start with net profit. Compare it with the dollars earned by cash and passive exposure, then examine drawdown and return variability. Each comparison uses one asset plus cash. Each book is a separate use of the same starting capital. Never sum the profits across books.

## Run

From the repository root with Python 3.12 and uv, provide a historical CSV and a fresh destination directory. Replace the example date with the first execution date in your study.

    uv run --frozen python -m archer.compare bars.csv runs/study01 --first-fill 2017-01-03 --capital 100000 --cost-bp 10

To exercise the same command on generated data without a vendor account, run the CLI test.

    uv run --frozen pytest -q -s tests/test_compare.py::test_cli_on_csv

The exact header and two illustrative rows are below. Supply at least 253 completed sessions before the first fill for a 252-session return and at least two execution sessions. Dates must follow the XNYS calendar without gaps or duplicates.

    asset,session,open,close,split,dividend_per_old_share,cash_return_bp
    EXAMPLE,2016-12-30,99,100,1,0,0
    EXAMPLE,2017-01-03,101,102,1,0,0

Use unadjusted prices from a validated tradable instrument. Supply new shares per old share, dividends per old share credited at the open and cash accrual in basis points on prior cash. A value of zero explicitly assumes no cash yield for that interval. The CSV reader checks shape, values and calendar continuity. The researcher remains responsible for instrument eligibility, data provenance, publication times, action conventions and realistic costs.

## Protocol

| Book | Decision | Schedule |
| --- | --- | --- |
| cash | Remain in cash | Initial target |
| buy_hold | Buy 100% and retain shares | Initial target |
| fixed60 | Target 60% in the asset with the balance in cash | Every 21 sessions |
| trend | Target 100% if the trailing 252-session total return is positive, otherwise cash | Every 21 sessions |
| reversal | Target 100% if the trailing 21-session total return is negative, otherwise cash | Every 21 sessions |

These two trading rules are controls for research. Neither is an approved policy. Intervals count from the first fill. The signal index compounds close-to-close returns including splits and dividends, with distributions reinvested at the close for signal calculation. Actual portfolios receive dividends as cash. Only completed returns appear in the decision snapshot. Missing inputs cannot be cited as evidence. The runner stops if a required signal is absent.

All decisions lock before the next open. The paper ledger applies idealized fractional fills, charges the same proportional cost to buys and sells and marks positions to the close. Between rebalances it preserves shares. There is no exit charge on unsold positions. Liquidity, market impact, tax and operational outages require additional modeling.

## Read the results

- Each book has a JSONL journal containing its starting conditions and alternating decisions and fills.
- `wealth.csv` includes the opening mark and all session closes. Net profit equals ending economic wealth minus starting capital. Drawdown is the largest percentage decline from an earlier peak, including the starting mark.
- `report.json` records the normalized input hash, dates, assumptions, portfolio metrics and pairwise differences. A positive `vs_buy_hold` means the book finished ahead of buy-and-hold in currency units. Traded value counts both purchases and sales.
- Annual certainty-equivalent return in percent is 100 × 252 × (mean daily return − 1.5 × sample variance of daily returns). This assumes risk aversion 3. Differences use each portfolio's own variance and are reported in basis points. The estimate is descriptive and can be unstable over short samples.
- In Python, pass additional strategies through `compare(..., candidates={"rule_v1": Plan(my_strategy, interval=21, daily_expense=2.0)})`. The expense is paid from an external budget each trading session, including no-trade days. Cumulative expenses reduce reported economic wealth once and leave trade sizing unchanged. The command defaults to zero overhead. Preserve custom policy settings and code revisions separately.

Use a new directory for each run. A failed run can leave journals without a completed report. Review all attempted policies and cost assumptions. A historical winner alone does not justify deployment.
