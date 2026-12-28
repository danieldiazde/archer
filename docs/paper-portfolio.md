# The paper portfolio

A pretend portfolio that follows the [stock score](stock-score.md). It shows what a real account might have earned after trading costs, next to an index fund (SPY, a fund that holds the 500 largest US companies).

**It is a container, and only on paper.** The score holds no new information, so nobody expects this portfolio to beat the index by itself. Later, ideas that pass their tests can feed the same container. Nothing here places an order.

## The limits

Fixed by the owner on December 24, 2026. The code stops if a round would break one.

| Limit | Value |
| --- | --- |
| Stocks | At most 40 |
| Size when bought | 2.5% of the portfolio each |
| One industry | At most 20%, so at most 8 stocks |
| Borrowing and betting against a stock | Never |
| Compared with | SPY, after costs |

The limits hold when a stock is bought. Between two rounds, prices move and a position can grow past them.

Sometimes a stock should leave but cannot be sold, because it does not trade on the day of the round. It then keeps its place: it still counts as one of the 40 and as one of the 8 in its industry. The last new stocks on the list that no longer fit are not bought.

## The rules

A **round** is one new choice of stocks, made when the scores are locked, about every four weeks.

| Question | Rule |
| --- | --- |
| Which new stocks can enter? | Only the best tenth of all scores. A [new listing](listings.md) has no score in its first year |
| Which held stocks can stay? | Those still in the best fifth. Trading costs money, so a held stock gets more room |
| In which order? | Held stocks first, then new ones, best first. Ties go by ticker. A full industry is skipped |
| Fewer than 40 qualify? | The rest stays in cash. The bar never drops |
| When is the list fixed? | Before the next market open. It is never changed or replaced afterwards |
| At what price does it trade? | The open of the session after the scores |
| What happens to kept stocks? | Each goes back to 2.5% |
| Dividends | Included, through adjusted prices |
| Cost | Half of the cost of buying and selling once, on every dollar bought or sold. It depends on how much the stock trades |
| Cash | Earns nothing. This makes the portfolio look slightly worse than it would be |
| No price at the first open, or no place left | Not bought. Its 2.5% waits in cash until the next round |
| No price for a while, then again | The last value carries over. A stock that cannot trade on a round day stays as it is, and the others shrink if cash runs short |
| Prices stop for good | The last known result counts, and the money waits in cash. The selling cost is charged at the next round. For the first five sessions the stock still counts as held, because its price may only be late |
| The source deletes a stock | Its stored results count, or the [score's weekly note](stock-score.md#stocks-that-disappear) if that is newer. So a loss does not disappear with the stock |
| A [price that no holder earned](studies/crowd-jumps-revision.md#the-rule) | The stock ends at its last good value |
| Many prices missing at once | If more than 5% of the stocks have no price on their day of purchase, or lose all prices between two runs, that looks like a failed download. Nothing is written, and the next run tries again. After four weeks, stocks that lost all prices count as gone |

## One trade, worked through

A portfolio is worth USD 10,000, all in cash. It buys one stock. Buying and selling once costs 0.60% for this stock, so one trade costs 0.30%.

The target is 2.5% of the value **after** the cost. If `v` is that value, then `v + 0.30% × 2.5% × v = 10,000`. So `v` is USD 9,999.25. The purchase is USD 249.98 and the cost is USD 0.75.

## What is stored

Only decisions and short notes. Price sources restate old prices after splits and dividends, so the whole history is computed again on every run. But sources also delete stocks that left the market. So each run notes how every purchase has done.

| File | Content |
| --- | --- |
| `book/<date>.json` | One round: stocks, costs, industries, the orders and the time of writing. Never replaced |
| `book/results.json` | For each round and stock: the return from the purchase to the sale, or to the last known day. Used only where the source has lost the prices |
| `book/value.csv` | One line per session: value (starts at 1 before costs), index, share of cash and number of stocks |
| `book/summary.json` | Totals so far. `not_bought` lists, for each round, the stocks on the list that were not bought |

The orders are written for a portfolio of USD 10,000, in dollars before costs, and leave out trades under USD 1. They rest on the last known close, so real trades at the next open would differ a little. `orders_from` says whether they start from the computed weights or, if those are old, from the last targets.

## How it will be judged

- Against SPY, after costs. The largest fall from a peak is shown for both.
- Before 12 rounds the numbers mean almost nothing.
- Yearly rates appear only after 252 sessions, about one year.
- A good result does not authorize real money.

## Limits of the method

- Fills are assumed at the official open. A real order can get a worse price, and costs are only estimates by trading group.
- Shares can be split into any fraction.
- Taxes, currency exchange and account fees are left out. Dividends count in full and are reinvested in the same stock at once.
- SPY pays its cost only when bought, and neither side pays a final sale.
- A stock that stops having prices keeps its last known value. The real result of a failure can be worse.
- If a stock vanishes and the source deletes its prices before the first weekly run of a round, it counts as never bought. A loss of up to 2.5% of the portfolio can hide behind each one, so `not_bought` keeps them on record.
- After the source deletes a stock, its days inside a round are lost. Its value stands still until the day of the stored result. So older lines of `value.csv` and the largest fall can shift, while the value after the sale stays right.
- A ticker reused later by another company could be read as the same stock coming back.
- If an old price is restated or a late price arrives, past values can change. The stored decisions do not.
