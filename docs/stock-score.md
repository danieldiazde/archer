# The stock score

Every four weeks, Archer scores all companies of the [company table](company-table.md) with one fixed formula, writes the scores down before the market opens, and checks four weeks later whether the best ones did better than an index fund.

**It is a yardstick, not an edge.** It holds no new information. The formula uses well-known ideas about public numbers, and [most funds built on similar ones trailed the market](decisions/0017-stock-universe.md#evidence). The AI arm will answer the same questions on the same days. If it cannot beat a free formula, it is not worth paying for. Nothing here places a trade.

## The formula, version 1

Four parts with equal weight. Fixed on December 23, 2026, before any score existed, and never fitted to data.

| Part | Better means | Measured by |
| --- | --- | --- |
| Trend | The stock rose more over the past year, without the last month | `year_return` |
| Cheapness | More earnings, cash and book value for the price | `net_income`, `operating_cash` and `equity`, each divided by `market_cap`. At least two must be known |
| Profitability | More gross profit and cash from what the company owns | `gross_profit` and `operating_cash`, each divided by `assets`. At least one must be known |
| Careful growth | Assets grew **less** in the past year | `assets` against `assets_before` |

Growth counts against a company. That sounds wrong, but companies that expanded their assets quickly [have tended to do worse afterwards](https://alphaarchitect.com/asset-growth-anomaly-2/). The evidence for this part is the most disputed of the four.

- **Only within an industry.** A bank is compared with banks. So the score cannot turn into one large bet on a cheap or popular industry. An industry with fewer than 20 companies joins the rest.
- **No guessing.** If one part is unknown, the company gets no score. It is still followed, so that the average covers everyone.
- A change of the formula needs a new version, which runs beside the old one.

## The record

| Choice | Fixed value |
| --- | --- |
| When | On a weekend, once at least 18 sessions have passed since the last round. That is every four weeks |
| Locked | After Friday's close and before the next open. The [log](forecast-log.md) refuses anything later |
| Return | From the next open to the close 20 sessions later, minus SPY |
| Chosen | The best tenth, with equal weight. About 250 stocks if 2,500 have a score |
| Cost | The assumed cost of buying and selling once, by trading group, for every stock that enters |

Two comparisons matter. **Against the index** shows whether the choice was worth more than doing nothing. **Against everyone** compares with the average of all companies in the table. Small companies weigh more in both the choice and that average, so it shows whether the score adds anything.

## Stocks that disappear

A stock can go bankrupt or be bought while it is held, and free sources then delete its prices. Leaving it out would make the results look too good. So Archer notes every open stock's result once a week. If a stock has no price for five sessions after the end, the last note counts, and the money waits in cash. Movement after the last note is lost, at most about a week. A stock that never had a usable note is counted as unknown.

If more than 5% of a round is missing at once, that looks like a failed download. Then nobody is declared gone.

A [price that no holder earned](studies/crowd-jumps-revision.md#the-rule) ends a stock's record in the same way.

## How it will be judged

- **Before 12 rounds** there is no range, only averages. They mean almost nothing.
- **After 26 rounds**, about two years, the formula is reviewed. If the best tenth did not beat everyone after costs on average, it stays only as the AI's opponent and never feeds a paper portfolio.
- A good result does not authorize real money. A small edge takes several years to show.

A [paper portfolio](paper-portfolio.md) of 40 stocks follows these scores inside the owner's [limits](decisions/0018-paper-portfolio.md).

## Known limits

- The table describes the day before the last session, so scores are two sessions old when they are first used.
- Rounds with holidays overlap by a session or two.
- Banks and insurers often lack gross profit. Their profitability then rests on cash flow alone, which is a poor measure for a bank.
- The [table's limits](company-table.md#known-limits) apply, above all the share counts.
