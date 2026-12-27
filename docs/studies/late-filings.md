# Do stocks keep falling after a company says its report will be late?

Registered December 23, 2026, before collecting any late notice or price.

## Question

A listed company that cannot file its quarterly or annual report on time must tell the SEC with a Form 12b-25, shown as NT 10-Q or NT 10-K. [Bartov and Konchitchki (2017)](https://faculty.haas.berkeley.edu/yaniv/files/Papers_Publications/SEC-Filings-Regulatory-Deadlines-Capital-Market-Consequences_Bartov-Konchitchki_AH.pdf) studied 2,115 first notices for periods from 2000 to 2008. After the first reaction, those stocks lost about 5% more than expected in the next 60 trading days, and kept falling for about 180.

Does that still happen, in stocks that Archer could trade? If so, it is a second reason **not** to own a stock, next to [crowd jumps](crowd-jumps.md).

## Plan

| Choice | Fixed value |
| --- | --- |
| Notices | Every NT 10-K and NT 10-Q in the SEC's quarterly index since 2014, from any company that still has a ticker |
| First notice | A notice within 365 days of the company's previous one is ignored |
| Return | From the first open after the filing date to the close 63 sessions later, minus SPY |
| Comparison | The average over the same days of the stocks in the same trading group, among the 1,000 companies of the first crowd study |
| Prices | From January 2, 2015 |
| Range | 95%, resampling whole quarters |

The trading groups are those of the earnings study. Stocks that usually trade less than $2 million a day are left out. The comparison companies were chosen without looking at late notices, so some filed late themselves. The index gives a date without an hour. Waiting for the next day's open is always late enough.

**It passes** if the whole range is below zero and the average is negative before and after January 1, 2021. **It fails** if the whole range is above −75 basis points, so that avoiding these stocks would gain little in three months. Anything else is inconclusive.

These results are secondary and cannot rescue the main one: 5 and 21 sessions, each trading group, and annual against quarterly notices.

**What it can detect.** From simulations with skewed returns and notices bunched after each deadline. The spread of 35% per stock is a guess to be checked against the result.

| Notices | Passes without any effect | Passes with half the published effect | Passes with the published effect |
| --- | --- | --- | --- |
| 300 | 4–6% | 19–25% | 61–69% |
| 600 | 4–5% | 30–41% | 81–88% |
| 1,000 | 3–4% | 40–57% | 92–98% |

Published effects usually shrink, so an inconclusive result is likely if there are few notices.

## Before it runs

The [crowd repeat](crowd-jumps-repeat.md) showed that one broken price can decide an average. So the study uses the [rule for broken prices](crowd-jumps-revision.md#the-rule), added on December 23, 2026, before any notice or price was collected. A company that goes bankrupt after a late notice and returns with new shares drops out, and is counted. Its loss is not in the average, which again makes a pass cautious.

## Known limits

- **Missing failures.** Companies that later went bankrupt or were removed from the market have no ticker and no free prices. Late filers fail more often than others, so the real loss is probably larger than measured. A pass would be cautious. A failure would not settle the question. The report counts how many late filers are missing in each year.
- Late filers have often fallen already. Stocks that fell tend to keep doing worse, so the effect may partly be weak momentum. This test does not separate them.
- A stock whose trading stops within 63 sessions drops out, and is counted.

## Run it

It needs the company list of the first crowd study.

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/late-filings late-collect --compare runs/crowd-jumps/companies.jsonl
uv run --frozen python -m archer.events runs/late-filings late-prices
uv run --frozen python -m archer.events runs/late-filings late-measure
```

## Afterwards

If it passes, log new notices every night like the crowd warnings, and offer it as an input to a combined score of stocks. If it is inconclusive because of missing failures, the honest next step is a price history that includes them, which costs money and needs its own decision.

## Result

**Pass, but against an unfair comparison.** Run once on December 25, 2026, with prices through December 17, 2026. Input fingerprint `3e911519f424`.

**The fault was found the same evening, after the result.** The late companies came from the SEC's whole list. The companies to compare with were every third one among the first 3,885 of that list, which is sorted by today's market value. So the yardstick held companies that are still large today, which means that they did well since. In a simulation where a notice means nothing, that alone gives a loss of 0.7% to 1.5%, and up to 3% in small stocks. The numbers below stay as they were measured. The [fair repeat](late-filings-fair.md#result) of December 26, 2026 found a loss of 3.55% for these years and no reliable one for 2004 to 2014, so the pass does not count.

| 63 sessions, compared with stocks of the same trading group | Average | 95% range | Notices |
| --- | --- | --- | --- |
| **All first notices** | **−4.68%** | **−8.30% to −1.20%** | 521 |
| Before 2021 | −1.46% | −4.82% to +2.62% | 180 |
| From 2021 | −6.38% | −11.88% to −1.51% | 341 |

| Secondary | Average | 95% range | Notices |
| --- | --- | --- | --- |
| 5 sessions | −1.32% | −2.42% to −0.38% | 531 |
| 21 sessions | −0.57% | −2.95% to +1.66% | 530 |
| Large stocks | −4.01% | −10.25% to +4.75% | 85 |
| Middle | −2.29% | −8.06% to +4.15% | 188 |
| Small | −6.72% | −10.98% to −2.59% | 248 |
| Annual reports | −2.43% | −8.02% to +2.43% | 281 |
| Quarterly reports | −7.32% | −11.27% to −3.31% | 240 |

**How far to trust it.**

- Part of the loss comes from the unfair comparison above.
- It says which stocks to avoid. It does not say what to buy. With about 45 notices a year, a portfolio of 40 stocks would rarely hold one.
- The loss before 2021 is small, and its range includes zero. The average was negative in both parts, which is all the plan asked for.
- The loss is uneven: some in the first week, little after a month, most of it later. A steady slide would be easier to believe.
- The comparison only matches the trading size. Late companies have often been falling, and falling stocks tend to do worse. **Whether the notice adds anything to that is open**, and it decides whether this is new information. The [fair repeat](late-filings-fair.md) compares with similar stocks.
- Companies that failed later are missing. In 2016, 367 of 1,710 late companies were still listed, in 2025 it was 669 of 1,006. For 44 tickers there were no prices. Both hide part of a real loss.
- It contains no costs. Avoiding a stock costs nothing. Betting against one needs borrowed shares, and their price is not known here.
