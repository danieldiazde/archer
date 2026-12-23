# Do stocks that jump on heavy trading without company news fall back?

Registered December 22, 2026, before collecting its filings or prices, and before any result of the [earnings study](earnings-drift.md) was seen.

## Question

Some stocks soar because many small investors buy them at once, often after a tip on social media. Archer cannot read those posts yet, but a crowd leaves traces: a large jump on heavy trading, with no filing from the company to explain it. Do such stocks do worse than similar ones over the next month?

If so, Archer has a rule for what **not** to buy. In [a study of Robinhood users](https://econpapers.repec.org/RePEc:bla:jfinan:v:77:y:2022:i:6:p:3141-3190), the stocks bought most intensely each day lost 4.7% over 20 days compared with a model of normal returns.

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Every third entry of the SEC's ticker list, until 1,000 active domestic filers |
| Jump | The stock's daily return minus SPY is at least 3 times its usual daily move, and its volume at least 3 times the usual, both compared with the 63 sessions before |
| No news | No Form 8-K accepted between the close two sessions earlier and the close of the jump |
| Repeats | A move within 21 sessions of the last one in the same stock is ignored |
| Return | From the next open to the close 21 sessions later, minus SPY |
| Comparison | The average of all other stocks in the same trading group, over the same days |
| Range | 95%, resampling whole quarters |

The trading groups are those of the earnings study. Stocks that usually trade less than $2 million a day are left out.

**It passes** if the whole range is below zero and the average is negative before and after January 1, 2021. **It fails** if the whole range is above −25 basis points, so that avoiding these stocks would gain almost nothing. Anything else is inconclusive.

These results are secondary and cannot rescue the main one: 5 and 63 sessions, each trading group, jumps that had a filing, and large falls without one. The comparison with jumps that had a filing shows whether missing news matters, or only the jump.

**What it can detect.** These figures assume a typical spread of 18% per event and quarters that move the average by 1.5%. They are guesses to be checked against the result.

| Events | Average loss needed for an 80% chance of passing |
| --- | --- |
| 500 | 234 basis points |
| 1,500 | 145 |
| 3,000 | 112 |

## Known limits

- **It does not see the crowd.** A jump without an 8-K can also come from an analyst, a competitor, a court, a news story or a takeover rumor. A pass would say that such jumps fade, not that small investors caused them.
- An 8-K can legally arrive days after the event. Such a jump counts as unexplained, because nobody reading filings knew better at the time.
- The list holds companies that exist today. Those that jumped and later collapsed are missing, so the true losses may be larger. A pass is therefore easier to trust than a fail.
- A pass supports avoiding these stocks. It says nothing about betting against them, which has borrowing costs and no limit on losses.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/crowd-jumps crowd-collect
uv run --frozen python -m archer.events runs/crowd-jumps crowd-prices
uv run --frozen python -m archer.events runs/crowd-jumps crowd-measure
```

## Afterwards

If it passes, log it as a warning on new jumps, and test whether leaving those stocks out improves the earnings rule. Then posts become worth paying for: an AI could read why people are buying, and has to beat this simple rule.

## Result

Not run yet.
