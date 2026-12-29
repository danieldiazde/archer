# The bench: one test for every idea

Every new idea about stocks is judged by the same code with the same rules: [`events/bench.py`](../src/archer/events/bench.py). Until now each study brought its own measuring code. That made results hard to compare, and left room to choose a kind measurement after seeing the data. The finished studies stay as they are. The study of [small buyback offers](studies/small-offers.md) keeps its own rules, because it counts dollars per offer.

## What is measured

A **signal** names a stock and the last close that was known at the decision. The trade is at the next open. It ends at the close 5, 21 or 63 sessions later. A session is one trading day.

The **value** of one signal is the stock's return minus the average return of the other stocks in its trading group over the same days. A trading group holds stocks that trade similar amounts of money. An event needs at least 10 others. Events that cannot be measured are counted, with the reason.

| Kind | Meaning | Main number |
| --- | --- | --- |
| `ranking` | A higher score is better | The best fifth minus the worst fifth, minus the cost of both |
| `buy` | Buy every signal | Value minus cost |
| `avoid` | Stay away from every signal | Minus the value. Avoiding costs nothing |

With `charged=False` the costs stay out. Then the question is only [what a signal knows](decisions/0022-team.md), and a `pass` means a place in a team, not an edge.

A positive main number is always good. Costs for buying and selling once are 0.10%, 0.25% and 0.60%, by trading group. A ranking compares scores within one trading group and calendar quarter. Tied scores share the places they cover, so nothing is cut at random. `order` says whether higher scores went with higher values within a week: 1 is perfect, 0 is none.

`median_bp` shows the typical value before costs. For a ranking it covers the favorites. A basis point (bp) is 0.01%.

## Comparing with similar stocks

A trading group leaves a lot of shared movement. A score that happens to like technology stocks looks brilliant in a good month for technology. `neutral` removes more of it. On each day it explains every stock's return by its trading group, its industry (if given) and four facts known at that close:

- its return over the past year, without the last month
- its return over the last month
- how much its price moved from day to day over 63 sessions
- how much money is usually traded in it

What is left is the new return. A fact's rank counts all stocks of the day that are in one of the three trading groups together. A missing fact counts as the middle. Industries with fewer than 10 stocks are put together, and if fewer than 10 stocks are left there, their return is unknown. A day with fewer than 200 stocks, or fewer than 10 per fitted number, gives unknown returns. It removes only effects that grow steadily with a fact's rank, so a step or a curve can partly remain.

## Two checks of luck

1. **Range.** Draw stretches of weeks again and again, with repeats, and recompute the main number. The middle 95% of the results is the range. A stretch spans at least two holding periods, because holdings of nearby weeks share days.
2. **Luck.** How often does chance, trading for free, do as well as the idea does after paying its costs? A ranking shuffles the scores' weights among events of the same group and week, so a good week for everyone cannot help. `buy` and `avoid` swap each stock for a random one of the same group and days.

| Verdict | Meaning |
| --- | --- |
| `pass` | The whole range is above zero and chance does as well at most 2.5% of the time |
| `fail` | Even the top of the range is below 25 bp, so the edge is not worth having. This is asked first, so a sure but tiny edge fails too |
| `inconclusive` | Anything else. The data cannot tell |
| `too few events` | Fewer than 100 usable events, or fewer than 8 stretches |

### One short period

One earnings season has only one or two independent stretches. Set `stretch=1` to resample single weeks. The report then says `"range_covers": "companies"`. The range covers only luck in which companies were picked. Luck in the period itself, such as a style that was popular that month, needs a repeat in another period.

## How to use it

```python
from archer.events import bench, crowd

data = crowd.panels(frames, index)          # daily prices of each stock and SPY
fair = bench.neutral(data, frames, index, sectors)
plan = bench.Plan("ranking", horizon=21)    # fixed before looking
report = bench.judge(signals, fair, index, plan)  # columns: ticker, at, score
```

`at` is the row of `index` of the last known close. `smallest_visible` and `lucky_chance` help to plan a study before running it.

## How small an edge it can see

The edge that shows in 80% of studies, for a spread of 11% per event and events that do not depend on each other. Real events often move together, so the true figure is larger. The [idea checker](ideas.md#how-it-knows-what-a-test-can-see) adds that part.

| Events | `buy` or `avoid` | `ranking` |
| --- | --- | --- |
| 500 | 138 bp | 436 bp |
| 2,000 | 69 bp | 218 bp |
| 5,000 | 44 bp | 138 bp |
| 20,000 | 22 bp | 69 bp |

## How often a worthless idea passes

Measured in invented worlds with 150 stocks, fat-tailed returns and shared weekly shocks. Costs were set to zero, so only the statistics stood in the way.

| Worthless signals in independent weeks, 1,000 worlds each | Passed |
| --- | --- |
| `ranking` | 2.0% |
| `buy` | 2.5% |
| `avoid` | 1.8% |

**Repeated signals are harder.** The same stocks were signalled every week for two years, 200 worlds. With single weeks as stretches, 13% to 16% passed. With the default stretches, 5.5% to 6.5% passed, which is still above the ideal. The luck check alone passed 13% to 16%, because it does not see that signals repeat. So never set `stretch=1` for signals that repeat.

**One earnings season is harder too.** 2,400 releases, most of them in five weeks, `stretch=1`, real costs unless noted, 2,500 to 5,000 invented seasons per line. A hidden swing means that favorites and least liked drift apart by a random amount each month, for a reason that no fact explains.

| A ranking that is worth nothing | Passes one season |
| --- | --- |
| No edge, no costs | 2.2% |
| Worth exactly its costs | 2.1% |
| No edge, hidden swing of 1% a month | 1.3% |
| No edge, hidden swing of 2% a month | 5.9% |
| Worth exactly its costs, hidden swing of 1% a month | 5.3% |

These lines use a fast stand-in for the shuffle. About 700 seasons with the real code gave 1.9% for the second line. A swing is dangerous because more events make the range narrower while the swing stays. A repeat in another season helps a lot: two passes in a row happen in at most 0.4% of the cases above.

## Limits

- The list holds today's companies. Those that failed are missing, which flatters anything that buys weak stocks.
- Costs are assumed, not measured.
- A ranking within a quarter compares an event with events that come later in the quarter. A real buyer could not do that. Use `cell="W"` or `"D"` when this matters.
- An event whose later return is unknown drops out before the ranking.
- The luck check assumes that the signalled stocks move about as much as the ones they are swapped or shuffled with.
- A range from few stretches is somewhat too narrow.
- Passing earns only a repeat on other data, never money.

## Counting attempts

Every registered idea goes into the table of [decision 0015](decisions/0015-stopping-rule.md), including failures and changed versions. Any pass is shown with the number of tries and `lucky_chance(tries)`, the chance that at least one of that many worthless ideas passes: 2.5% for one try, 12% for five, 22% for ten. It assumes independent tries and the ideal rate of 2.5%, so it is a lower guide after repeated signals or hidden swings.
