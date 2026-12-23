# Do prices keep moving after a chief executive leaves?

Registered December 22, 2026, before collecting any filing or computing any result.

## Question

A company reports that its chief executive is leaving. The first reaction happens within minutes, before Archer could trade. Is there a further move from the **next open** that would pay for trading it?

Published studies disagree on the direction of the first reaction, so this test does not assume one.

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | The first 500 active domestic filers in the SEC's ticker list |
| Events | Form 8-K with item 5.02 since January 2, 2015, flagged by [rule version 1](../../src/archer/events/departures.py) |
| Left out | Filings that also report earnings (item 2.02), and repeats within 90 days |
| Decision | The last close before the first open at least 15 minutes after acceptance |
| Return | Next open to the close five sessions later, minus SPY over the same window |
| Comparison | The same stock's average on days more than 21 sessions from any event |
| Range | 95%, resampling whole months |
| Cost | 30 basis points for buying and selling the stock and its SPY hedge |

**It passes** if the whole range lies beyond 30 basis points on one side and the average has the same sign before and after January 1, 2021. **It fails** if the whole range lies inside 30 basis points. Anything else is inconclusive, including fewer than 30 events in either half. The 1-session and 21-session results are secondary and cannot rescue the main one.

Passing is harder than finding an effect, because the whole range must clear the cost. These figures assume independent events with a typical spread of 4.5%:

| Events | True average move needed for an 80% chance of passing | Chance of the "fails" verdict if there is no effect |
| --- | --- | --- |
| 300 | 103 basis points | 0% |
| 500 | 86 | 0% |
| 900 | 72 | 3% |
| 1,500 | 63 | 47% |

An inconclusive result is therefore the most likely one, and it must not be read as "almost passed".

## Known limits

- The list holds companies that are large today. Failed and acquired companies are missing. Comparing each stock with itself removes most of that hindsight, not all of it. A stock that fell after losing its chief executive and disappeared is not here.
- The rule reads one sentence at a time. Label 30 flagged and 30 unflagged filings by hand before trusting the result. If fewer than 24 of the 30 flagged filings are real departures, fix the rule under a new version and say so here.
- The news can appear before the filing. The study measures what remains after the filing, which is what a filing reader could use.
- Yahoo prices are used without a second source.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/ceo-departures collect
uv run --frozen python -m archer.events runs/ceo-departures sample
uv run --frozen python -m archer.events runs/ceo-departures measure
```

The SEC asks automated readers to identify themselves. The address is sent only to the SEC. Collecting takes about an hour at a polite speed and can be resumed. The feed's clock is UTC, and the report checks it against the filings' own time. The first version read it as New York time. This was corrected before any filing was collected.

## AI comparison, later

An AI reader will judge the same filings and say how much and which way. Its past answers are not evidence, because a model may remember what happened. Only filings that arrive after its answer is locked will count, in the [forecast log](../forecast-log.md).

## Result

Not run yet.
