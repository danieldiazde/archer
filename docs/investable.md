# Which assets can Archer study today?

The [paper catalog](../config/paper_universe.json) defines fixed research baskets. Membership is an explicit hypothesis. The data check determines which baskets can run intact. No account eligibility, broker access or order placement is implied. The forecast experiment retains its original separate signals and volatility-product universe.

## Refresh

Run from the project root with uv. Use a new destination for every observation. This example downloads daily bars from January 2, 2019 through the last completed XNYS session, writes a local manifest and runs a comparison of the core basket.

    uv run --frozen python -m archer.investable runs/review-01 --compare core --first-fill 2020-01-03

For a data check alone, omit both comparison arguments. To test a different order size, run a separate check.

    uv run --frozen python -m archer.investable runs/review-02 --order-usd 5000 --participation-bp 100

The command runs on demand. It does not install a scheduler. The comparison starts with $100,000 per paper portfolio, charges 10 bp per traded leg by default and uses zero cash yield. Change costs with `--cost-bp`. The order-size screen is independent of the comparison's starting portfolio size. The first fill requires 253 prior closes and at least two evaluation sessions. Change the history start with `--start`.

## Universe v1

| Profile | Research question | US-listed symbols |
| --- | --- | --- |
| core | Does allocation across different markets help? | SPY, EFA, EEM, IEF, GLD, DBC |
| equities | US large and small caps, developed ex-US and emerging markets | SPY, IWM, EFA, EEM |
| bonds | Treasury maturity, inflation and corporate credit | SHY, IEF, TLT, TIP, LQD |
| commodities | Gold and diversified commodity futures exposure through listed products | GLD, DBC |
| sectors | US sector rotation | XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, XLU, XLV, XLY |
| factors | Continue the earlier US equity style comparison | MTUM, QUAL, SIZE, USMV, VLUE |

Baskets overlap. Run them as separate alternatives. Pooling all names by default would give US equities extra weight just because they have more representatives. With two products the top-two strategy is identical to equal weighting. No cryptocurrency, direct futures, short selling or leveraged products are included in the catalog. A new ticker needs an instrument and currency review before inclusion. The loader validates the catalog structure only.

## Data and checks

- The adapter requests Yahoo Finance through [yfinance](https://github.com/ranaroussi/yfinance) with daily OHLC, adjusted close, volume, dividends and splits. The provider's end date is exclusive. The target is the last official calendar close at or before the observation time, including early closes. A vendor delay can block a run. There is no substitution with an older observation.
- Check every XNYS session from the requested start. Missing, extra, disordered or duplicate dates, invalid OHLC, missing fields, nonpositive volume, nonfinite prices and negative actions block the symbol. Adjusted-close changes must reconcile with reported cash distributions to within 1 bp of the prior close. Unexpected adjustments require investigation.
- [Yahoo OHLC already incorporates splits](https://ranaroussi.github.io/yfinance/advanced/price_adjustment.html) with automatic dividend adjustment disabled. The adapter works in these share units, preserves split information in the stored data, and passes a split multiplier of 1 to the ledger. Cash dividends and capital gains, when reported, are credited once on the event date. Adjusted close is for validation only. The standalone CSV command still expects explicit splits with unadjusted prices.
- For today's screen, compute the median of close times volume over the last 20 completed sessions. Require the reference order to be no larger than the chosen fraction of that value. The trial defaults of $100,000 and 100 basis points (1%) require at least $10 million of median daily traded value. This is a configurable assumption, not a forecast of fill quality. It does not model spreads, intraday depth or enforce historical per-order limits.
- A profile fails if any member fails. Other profiles can still run. A data-only refresh prints per-profile readiness. Explicitly requesting a blocked profile fails without scoring it. Never silently remove a missing or illiquid member or rewrite a failed run.
- The local `manifest.json` records the observation time in UTC, data cutoff, configuration hash, screening inputs, eligibility reasons and checksums of validated Parquet files. Reopening through `compare_profile` checks the current cutoff, universe configuration, membership and file hashes. Preserve the original manifest independently. Checksums alone cannot detect a coordinated rewrite.
- [Portfolio accounting](baskets.md) uses idealized next-open fractional fills. Historical comparisons use today's screened basket over revised history. That introduces selection bias. These are development diagnostics only. The screen does not reconstruct historical membership or what a data provider published on each past date. Fees, liquidity assumptions, dates and membership should be frozen before a prospective test.

Yahoo data here is for personal research. The output directory ignores new files in Git. Keep the vendor data local and check provider rights before any redistribution or other use. Automated CI tests use synthetic feeds and require no network access for prices.
