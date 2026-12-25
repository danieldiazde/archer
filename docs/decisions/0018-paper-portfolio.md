# 0018 · Let one paper portfolio with fixed limits follow the stock score

Accepted · December 24, 2026 · [Decision log](README.md)

## Context

The [stock score](../stock-score.md) ranks about 2,500 companies and measures its best tenth, about 250 stocks. Nobody with a small account can hold 250 stocks. Decision [0017](0017-stock-universe.md) said that a portfolio needs limits per stock and per industry first, and that the owner sets them.

## Decision

| Limit | Value |
| --- | --- |
| Stocks | 40 |
| Each stock when bought | 2.5% of the portfolio |
| One industry when bought | 20%, which is 8 stocks |
| Borrowing | None |
| Betting against stocks | None |
| Compared with | An index fund (SPY), after costs |

The [paper portfolio](../paper-portfolio.md) follows the score every four weeks. If fewer than 40 stocks qualify, the rest stays in cash.

**Why start before any signal works.** The score holds no new information, so a gain over the index would most likely be luck. The portfolio is a container. It shows costs, falls and mistakes in the accounting while nothing is at stake. A signal that passes its test and its repeat gets its own version next to this one.

## Alternatives

- Wait until a signal passes. Safer against false hope, but then the first real use would also be the first test of the accounting.
- Fewer, larger positions. One bad company could decide the result, and it would take longer to tell skill from luck.
- More positions. Closer to the index, with less to learn from each choice.
- Weights by score or by risk. That adds choices that would have to be tested. Equal weights are hard to beat and easy to check.

## Consequences and review

The limits hold at each purchase. Between rounds a rising stock can grow above 2.5%, and an industry above 20%. The next round sets them back.

Changing a limit needs a new decision and starts a new portfolio. The old one is never rewritten. Review after 12 rounds, or earlier if the portfolio falls 25% below its peak.
