# Comparing multi-asset paper portfolios

Each book receives the same initial capital and the same fixed universe. A strategy allocates that single budget across securities and cash. The books are alternative portfolios. Adding their profits together would count the capital repeatedly.

## Run locally

Supply a fresh output path and a CSV with one row per asset per session.

    uv run --frozen python -m archer.baskets panel.csv runs/basket01 --first-fill 2017-01-03 --capital 100000 --cost-bp 10

For a self-contained example and accounting checks, run the synthetic tests.

    uv run --frozen pytest -q -s tests/test_baskets.py

The schema matches the [single-asset comparison](comparison.md). Example rows for one day are shown below.

    asset,session,open,close,split,dividend_per_old_share,cash_return_bp
    A,2016-12-30,99,100,1,0,1
    B,2016-12-30,48,49,1,0,1

Provide unadjusted prices and explicit corporate actions. Cash earns the stated basis points once per session, regardless of asset count. All assets must have identical, consecutive XNYS dates in chronological order and identical cash rates. Missing, duplicated or mismatched rows abort the comparison. There is no forward filling. The built-in policies need 253 prior closes, positive trailing volatility and at least two evaluation sessions.

If only adjusted closes exist, use `--close-proxy` explicitly. Copy each adjusted price into both price columns, set split to 1 and dividend to 0. This models a decision at one close filled at the following close. The report identifies the approximation. Never interpret it as an opening auction.

## Books and inputs

| Book | Initial allocation and subsequent decisions |
| --- | --- |
| cash | All cash |
| buy_hold | Equal dollars at inception, then retain the shares |
| equal | Equal weights every 21 sessions |
| top_two | Split equally between the two highest trailing 252-session total returns, reset every 21 sessions |
| inverse_vol | Weight proportionally to the reciprocal of 63-session sample standard deviation of daily total returns, reset every 21 sessions |

All intervals count from the specified first fill. Signals use completed closes, including split and dividend adjustments. Rankings break ties by asset name. Largest fractional remainders receive spare basis points, with the same tie rule. The top-two rule always invests, even if every return is negative. With only one or two assets its weights reduce to equal weighting.

In Python, pass custom `BasketPlan` objects to `compare_baskets`. Each policy implements `decide(snapshot)` through the shared typed strategy interface. A snapshot contains the decision date, ID, current exposures and available signals. A proposal must reference that ID. Every asset must appear exactly once in an allocation with a nonnegative integer target in basis points. Totals above 10,000 are rejected. Cash receives the remainder. All-zero targets liquidate positions. Abstention preserves shares. An optional daily expense reduces economic wealth outside the trading account.

## How trades are funded

Orders are fixed before the next bar is applied. A split alters old shares, dividends accrue on old shares and prior cash earns the specified return. Let V be opening wealth, S the vector of opening security values, w the target weights as fractions and r the one-way proportional cost. The simulator solves for wealth v after costs.

    v + r × sum(abs(w_i × v − S_i)) = V

The left side increases strictly because r is below one and total target weight is at most one. Bisection on [0, V] gives a common post-fee budget. Each position receives its target fraction of that budget. Selling $10,000 of A and switching entirely to B at 10 bp funds a purchase of $10,000 × 0.999 / 1.001, about $9,980.02. Both legs pay costs. The simulator checks the cash identity after each trade.

## Review

- `events.jsonl` records the opening state, scheduled snapshots and orders, common market rows and all settlements. Unscheduled sessions preserve shares. Signed trade amounts follow the canonical asset order in the report. The file is an offline audit log with no restart protocol.
- `wealth.csv` includes the opening mark, followed by the aligned daily economic wealth of each book.
- `report.json` contains the normalized input hash, cost and schedule settings, and [common performance measures](comparison.md). Compare dollars and drawdown before interpreting the risk-adjusted differences. A failed run may leave partial files. Use a new directory for each run.

Fractional fills at a common price assume sufficient liquidity. Outcomes exclude taxes, price impact and forced liquidation. No strategy is promoted automatically. This comparison does not route orders or cross trades between books. A fixed historical universe can introduce selection bias. Establish eligibility and data availability independently before making a forward comparison.
