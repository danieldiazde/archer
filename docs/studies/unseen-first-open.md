# Does the AI reader pay if we buy at the first open after a release?

Registered December 26, 2026, after the first season of [unseen releases](unseen-releases.md) was measured, and before any release of the second season was read by the AI or compared with a return.

## Question

The [study of unseen releases](unseen-releases.md) buys after the second session around an earnings release. Its first season gave no clear answer. One of its side results buys earlier, at the first open after the release. There the companies with the best answers beat those with the worst by 2.14% over the next month, after costs.

So the reader may be right while Archer buys too late: other investors may need a day or two to work through the text, and by then the gain is gone. Or it was luck. The second season decides, with the same answers and the rule below.

This would be new information in Archer's sense: something in the text that the opening price does not hold yet.

## What is known

| Source | Finding |
| --- | --- |
| [First season](unseen-releases.md#result), as a side result | 2,544 releases from July to September 2026: +2.14% after costs, range +0.85% to +2.54%. Shuffled answers did as well in 1.6% of the draws. It was one of seven side results. Among seven worthless ones, one looks this good by luck in about 10% of the cases |
| [Lopez-Lira and Tang, 2025](https://arxiv.org/html/2304.07619v6) | 4,123 US companies from October 2021 to May 2024. After news in general, prices went on for one or two days in the direction that GPT-4 expected. **After earnings releases they did not.** Costs of 0.20% for each round trip used up the whole gain, and it became smaller every year |
| [Chen, Kelly and Xiu, 2026](https://arxiv.org/abs/2612.17923) | US earnings releases from 2012 to 2025. The fifth with the best text gained 1.84 percentage points more than the worst fifth in the 60 days after the announcement, also in 2024 and 2025 |
| [Study of repeated and new text, 2026](https://arxiv.org/pdf/2610.04094) | US releases from 2009 to 2023. From the second day on, good texts were followed by slightly lower returns, and only in very small companies |

The evidence points both ways. Nothing here is a reason to expect a pass.

## Plan

| Choice | Fixed value |
| --- | --- |
| Releases and companies | Those that the second season of [unseen releases](unseen-releases.md#plan) judges |
| Signal | The same answers of the same reader: the average of the twelve answers, checklist version 2. Nothing is asked again, so it costs nothing |
| Bought | At the first open that comes at least 15 minutes after the release reached the SEC |
| Held | 21 sessions |
| Return | What the stock earned beyond [similar stocks](../bench.md#comparing-with-similar-stocks) over the same sessions |
| Test | The [common test](../bench.md), kind `ranking`: the best fifth against the worst fifth within each trading group, over the whole season, minus the cost of both sides. Weeks are resampled one by one, as in the main study |
| Opening jump | From the last close before that open to the open itself, minus the same for the index |
| Early releases | Those that the SEC published on the evening before that open, or earlier. They reached it by 17:30 in New York, because it shows [what arrives later](https://www.sec.gov/submit-filings/filer-support-resources/how-do-i-guides/determine-status-my-filing) only on the next working day. In the first season these were 57% of the releases. Most others come out in the morning, and a nightly run cannot read them in time |
| Prices | The frozen prices of the second season |

**It passes** if all of these hold:

1. The whole 95% range is above zero.
2. Shuffled answers, traded for free, do as well as the real ones after costs in at most 2.5% of the draws.
3. The plain difference after costs is above zero too. It removes only the market and the average of the trading group.
4. The difference stays above zero after removing what the opening jump already says. Otherwise the AI only repeats the price.
5. The difference is above zero for the early releases alone, because Archer could act on no others.

**It fails** if the whole range is below 25 basis points. That is asked first. Anything else is inconclusive. If the main study cannot be measured, for example because too few releases have a score, this one is not measured either.

The first season gave the idea, so it does not count as a pass.

## What each result means

| Result | What follows |
| --- | --- |
| Pass | The first result of the AI arm that was announced before it was measured. A run in the evening then reads the releases of that day before the next open and locks its answers on paper. That record has to agree before a paper portfolio uses it |
| Inconclusive | Nothing is built on it. A third season with the same rule can follow in April 2027, as its own attempt, if the owner agrees to its cost of about $3 |
| Fail | The advantage of the first season was luck. The idea is dropped |

A pass never authorizes real money.

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | Both sides are releases of the same season, chosen by the same rules. Only the AI's score decides the side |
| Does the choice know the future? | The model was trained on data up to June 30, 2026, and the releases are from October on. The questions were fixed on December 22, 2026. The list of companies is today's, for both sides |
| How else do the sides differ? | Good releases often come from stocks that have been rising, and from some industries more than others. The comparison with similar stocks takes that out. Condition 4 takes out the first reaction of the price |

## What it can detect

From 4,000 simulated seasons per line, with the 2,544 releases of the first season in the same weeks and trading groups, a spread of 10%, 13% and 19% per stock, and the assumed costs, which take 0.54% from the difference. A hidden taste means that the market also likes or dislikes all good answers by a random amount of about 1% in that season. In 120 seasons per line, the common test itself gave about the same shares.

| Difference in 21 sessions, before costs | It passes | It passes with a hidden taste of 1% |
| --- | --- | --- |
| None | 0% | 3% |
| 1% | 6% | 14% |
| 1.5% | 15% | 25% |
| 2% | 31% | 37% |
| 2.75%, about what the first season showed | 65% | 59% |
| 4% | 94% | 87% |

A side result that is picked because it looked best is usually too large. If only half of it is real, a pass is unlikely, and "inconclusive" is the most likely answer.

## Known limits

- One season is a single stretch of time. A pass can still come from a taste of the market in those weeks.
- The official opening price is hard to get after news. Orders for the opening auction receive it, but few shares can trade there in small companies, so the assumed costs may be too low.
- Condition 4 asks only for the right sign. If prices go on in the direction of the opening jump and the AI does nothing but repeat that jump, all conditions still hold in 14% to 22% of simulated seasons. In the first season prices went the other way after a reaction.
- The early releases alone are too few for a verdict of their own. Condition 5 asks only for the right sign.
- The filing can reach the SEC later than the press reads it. Then the first open is not really the first, which makes a pass harder.
- The [limits of the main study](unseen-releases.md#known-limits) apply.

## Run it

It is measured together with the second season of the main study:

```sh
uv run --frozen python -m archer.events runs/unseen-2 unseen-measure --season 2
```

The result is under `first_open_study`.

## Result

Not run yet.
