# Does the AI reader pick better stocks from releases it has never seen?

Registered December 24, 2026, before reading any of these releases with the AI and before looking at any return that belongs to its answers.

## Question

The [AI reader](../decisions/0016-release-reader.md) answers twelve fixed questions about an earnings release. Do the companies with the best answers do better over the next month than the companies with the worst answers, by enough to pay for the trades?

Until now the plan was to wait for new releases, with a first answer in March 2027. There is a faster honest test. The provider states that this model was trained on data up to **June 30, 2026**. Releases published after that day are new to it, although we already know what the stocks did next. The questions, the instructions and the scoring were fixed on December 22, 2026, and are used here without any change.

This is new information in Archer's sense: something in the text that the price may not hold yet. It is the first test of that kind.

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Every company on the SEC's list with a stock exchange. Over-the-counter stocks are left out |
| Releases | The press release attached to a Form 8-K with item 2.02. A filing within 30 days of the company's last one is ignored |
| Season 1 | Published from July 2 to September 30, 2026 |
| Season 2 | Published from October 1, 2026 to the last day whose month is complete when season 2 runs, at most December 31, 2026 |
| Stocks | At least $2 million traded on a usual day, with complete prices for the 63 sessions before, in the trading groups of the [earnings study](earnings-drift.md) |
| Reader | Claude Haiku 5.5, checklist version 2, one answer per release. Main score: the average of the twelve answers |
| Bought | At the open after the second session around the filing. The nightly record uses the same moment, so both can be compared |
| Held | 21 sessions |
| Return that counts | What the stock earned beyond **similar stocks** over the same sessions: same industry and trading group, similar trading size, trend, last month and volatility. The [common test](../bench.md) removes these. Otherwise a reader that happens to like technology would look clever in a good month for technology |
| Measured by | The common test, kind `ranking`: the best fifth against the worst fifth within each trading group and season, minus the cost of both sides |

**A season passes** if all of these hold:

1. The whole 95% range is above zero.
2. Shuffled answers, traded for free, do as well as the real ones after costs in at most 2.5% of the draws.
3. The plain difference after costs is above zero too. It removes only the market and the average of the trading group.
4. The difference stays above zero after removing what the stock's own reaction to the release already says. Otherwise the AI only repeats the price.

**It fails** if the whole range is below 25 basis points. That is asked first. Anything else is inconclusive.

If fewer than 80% of the releases get a score, nothing is measured until the cause is found.

**Corrected on December 26, 2026, before any answer was compared with a return.** The instructions call null a good answer where a release does not say something. In 1,667 of the first 3,560 replies the model wrote only null there. The program expected null for the score and null for the quote, refused the whole reply and asked once more. After that, 696 of 2,597 releases had no usable reply, so the rule above would have stopped the study. A bare null now means that the release does not say. All replies are saved, so none is asked or paid again, and the first readable reply of each release counts. The questions, the instructions and the scoring are unchanged. The needless repeats cost about $1.17.

The range of a single season resamples weeks. It covers luck in the choice of companies. It cannot cover luck in the season itself, because one season is a single stretch of time. That is what the second season is for.

| Season 1 | Season 2 | What happens |
| --- | --- | --- |
| Fail | Not read, which saves its cost | The reader in this form is dropped as a way to pick stocks. The nightly reading stops, because it would cost money without a reason |
| Pass or inconclusive | Is read in January 2027, when its months are complete | See below |
| Pass | Pass | The first signal that survives a repeat. It enters a paper portfolio as its own version, next to one without it |
| One passes, the other does not. Or inconclusive, then fail | | Not confirmed. Nothing is built on it. The nightly record goes on and decides |
| Inconclusive | Inconclusive | Both seasons together are reported as a description. The nightly record goes on |

A pass never authorizes real money.

**Secondary results**, which cannot rescue the main one: 5 sessions, each trading group, buying at the first open after the release, the AI's single overall answer, the price reaction alone, the average of reaction and AI, and buying only the best fifth. The twelve questions are also reported one by one. With twelve tries one of them will look good by luck, so these are ideas for a later version and nothing more.

## What it can detect

Only a large edge. From 300 simulated seasons per line, with 2,400 releases, most of them within five weeks, a spread of 11.6% per stock, and the assumed costs, which take about 0.6% from the difference:

| Difference between best and worst fifth in 21 sessions, before costs | A season passes | It passes if the market also has a hidden taste of 1% a month |
| --- | --- | --- |
| None | 0% | 5% |
| 1% | 4% | 16% |
| 2% | 34% | 48% |
| 3% | 87% | 72% |
| 4% | 97% | 91% |

Real edges are usually smaller than that, so "inconclusive" is the most likely result even if the reader is worth something. Then the nightly record has to decide.

## Money

Requests are sent in batches at half price. A release costs about 0.12 cents, so a season costs about $3. The owner's limit for all reading stays at $5 a month. Each month is divided in advance between this study and the nightly reader:

| Month | This study | Nightly reader |
| --- | --- | --- |
| December 2026 | $4.50 | $0.50 |
| January 2027 | $3.50 | $1.50 |
| February 2027 | $0.50 | $4.50 |
| Later | $0 | $5.00 |

If a month's share is used up, the study waits for the next month. Releases are read in an order that does not depend on their date, and nothing is measured before all are read.

**Changed on December 26, 2026, before season 2 started.** The questions, the scoring and the rules that choose the releases stay as they are.

- **A small first batch.** A season begins with 25 releases. If fewer than 90% of the requests that are over have a readable reply, nothing more is sent until the cause is repaired. So a reader that is broken from the start costs cents. With the repaired reader, 99.8% of the first replies in season 1 could be read.
- **A later start.** Season 2 starts on January 12, 2027, and no longer on January 1. A release counts only when its 21 sessions are over, so on January 1 there would be releases from eight weeks. That is the fewest that the [common test](../bench.md) accepts for a verdict, and one empty week would waste the money. From January 12 on there are ten.
- **More of the money in January.** The study got $2.50 for January and $2.00 for February before, so it would have waited until February for the last releases. The nightly reader gets the difference back in February, when most companies report.

## Known limits

- **Two seasons are two periods.** A taste of the market that the comparison with similar stocks does not remove can help all good answers of a season at once. Two passes make that unlikely, and only more seasons can rule it out.
- **The training date is the provider's statement.** The later season is the safer one.
- Companies that left the market since July are missing. Those are few, and they are missing among good and bad answers alike. Companies that reached an exchange only after the season are included.
- The questions were written in December 2026 by people who had lived through these months. They name no company, sector or event.
- Waiting for the second session means that the first jump is not earned. That is on purpose: we cannot be faster than others.
- Costs are assumed by trading group.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/unseen-1 unseen-collect --season 1
uv run --frozen python -m archer.events runs/unseen-1 unseen-prices --season 1
uv run --frozen python -m archer.events runs/unseen-1 unseen-texts --season 1
```

Reading costs money and needs `ANTHROPIC_API_KEY`. The [private runner](../decisions/0014-forecast-host.md) does that step in batches and then measures once:

```sh
uv run --frozen python -m archer.events runs/unseen-1 unseen-measure --season 1
```

## Result

**Season 1: inconclusive.** Measured on December 26, 2026. The best fifth beat the worst by 0.48% after costs in 21 sessions, and the range goes from −1.18% to +1.25%. Shuffled answers did as well in 34% of the draws, so this is no sign of skill.

| What | Season 1 |
| --- | --- |
| Releases | 2,654 judged, 2,597 asked and answered, 2,544 with a score. The other 57 had no press release attached or a very short one |
| Best fifth against similar stocks, after costs | +0.02% |
| Worst fifth against similar stocks | −0.72% |
| Plain difference after costs | −0.95% |
| After removing the stock's own reaction | +0.76%, range −0.70% to +1.77% |
| Cost of reading | $4.28 |

By trading group the difference was −0.02% for large, +1.32% for middle and +0.39% for small stocks.

These side results decide nothing. With seven of them, one looks good by luck now and then.

| Side result, best fifth against worst after costs | Difference | Range | Shuffled answers do as well |
| --- | --- | --- | --- |
| Bought at the first open after the release | +2.14% | +0.85% to +2.54% | 1.6% |
| The AI's single overall answer | +0.54% | −1.56% to +1.44% | 26% |
| Held 5 sessions | −0.34% | −1.82% to +0.25% | 81% |
| Average of reaction and AI | −0.45% | −2.88% to +1.35% | 71% |
| The price reaction alone | −2.21% | −4.62% to −0.66% | 99.7% |

The first line became [a study of its own](unseen-first-open.md) for the second season. Of the twelve questions, how the company uses its capital came closest to the later returns, with a rank correlation of 0.07. That is an idea and nothing more.

By the [plan](#plan), the second season is read in January 2027. Even a pass there would not confirm the reader, because the first season did not pass.
