# Do companies that rewrite their reports do worse?

Registered December 25, 2026, before comparing any report with a return.

## Question

US companies publish four big reports a year: three quarterly ones (Form 10-Q) and one annual one (Form 10-K). Most of the text is copied from the year before. Do the stocks of companies that changed little do better over the next three months than those of companies that changed a lot, by enough to pay for the trades?

This is new information in Archer's sense, if the published research is right. The text is public from the first day, but the research finds no reaction on that day. The difference builds up over the following year, when the reasons for the changes come out.

## What is known

| Source | Finding |
| --- | --- |
| [Cohen, Malloy and Nguyen, 2020](https://www.nber.org/papers/w25084) | US companies from 1995 to 2014. Those that changed their reports most did worse, and prices did not react when the report came out |
| [Research Affiliates, June 2026](https://www.advisorperspectives.com/commentaries/2026/06/05/reading-between-lines-nlp-horizon-factor-investing) | The 1,000 largest US stocks from 2015 to 2025. The third that changed most trailed by about 2.4% a year, and the third that changed least gained about 1.7%. The article does not mention trading costs. The authors work for an asset manager |
| [A small replication](https://github.com/johnnypr/edgar-text-signals) | No reliable effect in a small sample |

**So a pass here is not a fresh discovery.** Others have already looked at most of these years. New in this test are trading costs, the comparison with similar stocks, and companies of middle size. Real confirmation can only come from reports that are published from now on.

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Every company on the SEC's list with a stock exchange, without funds |
| Stocks | At least $10 million traded on a usual day when the report came out, so the groups large and middle of the [earnings study](earnings-drift.md). Smaller stocks cost too much to trade for an effect of this size |
| Reports | Forms 10-K and 10-Q, published from January 1, 2016 in New York time, whose 63 sessions are over. Corrected versions (10-K/A, 10-Q/A) are ignored. If a period was reported twice on the same form, the first filing counts |
| Compared with | The report of the same company and form for the period that ended 350 to 380 days earlier, if it was already public. If several fit, the one closest to 365 days. Without one, the report has no score |
| Text | The main document. Parts that a reader cannot see are removed first |
| Words | Runs of at least three letters, in lower case. Numbers do not count. Each different word counts once |
| Share of words kept | The number of words that both reports use, divided by the number of words that at least one of them uses. 1 means the same words, 0 means none in common. This is the measure that both published studies use |
| Too short | A report has no score if it or the earlier one has fewer than 500 different words |
| Unreadable | A page that does not exist gives no score. The same goes for one that fails in three separate runs or holds fewer than 300 different words each time. If more than 2% of the reports have no usable text, or more than 2% of the companies with prices have no usable page, nothing is measured until a person has looked |
| Score | The place of the report among all scored reports of the same form from the same calendar quarter, from 0 (kept the fewest words) to 1 (kept the most). The day of the first open that left time to read decides the quarter. Annual and quarterly reports get separate places. The ranking then puts both side by side. If two reports of a company share the first open that left time to read, the one with the later period counts |
| Bought | At the open one session after the first open that left time to read the report. The [AI study](unseen-releases.md) uses the same moment |
| Held | 63 sessions, which is about the time until the next report |
| Return that counts | What the stock earned beyond **similar stocks** over the same sessions, from the [common test](../bench.md): same industry and trading group, similar trading size, trend, last month and volatility |
| Measured by | The common test, kind `ranking`: the fifth that changed least against the fifth that changed most, within each trading group and quarter, minus the cost of both sides |

**It passes** if all of these hold:

1. The whole 95% range is above zero.
2. Shuffled scores, traded for free, do as well as the real ones after costs in at most 2.5% of the draws.
3. The plain difference after costs is above zero too. It removes only the market and the average of the trading group.
4. The difference after costs is above zero both for reports published before 2021 and for those from 2021 on. An edge that only worked long ago is no use.

**It fails** if the whole range is below 25 basis points (0.25%) per 63 sessions. That is asked first. Anything else is inconclusive.

| Result | What happens |
| --- | --- |
| Pass | The next step is to score new reports every night, on paper. The AI step gets its own plan: it reads only the changed passages, and it has to beat this count. A paper portfolio may use the count only after a second pass on reports published from now on |
| Inconclusive | The next step is to score new reports every night, on paper, because that costs nothing. Nothing is built on it, and no AI is paid for it unless the owner decides so |
| Fail | The idea is dropped, and the AI step is not built |

A pass never authorizes real money.

**Secondary results**, which cannot rescue the main one: annual and quarterly reports apart, each trading group, 21 sessions, each side alone against its group, and a second measure of similarity that also counts how often each word occurs.

## What it can detect

From 4,000 simulated studies per line, with 43 quarters, 500 to 1,200 large and 600 to 870 middle-sized stocks, a spread per stock of 13% and 19% in 63 sessions, and the assumed costs, which take about 0.35% from the difference. A hidden swing means that both sides drift apart by a random amount each quarter, for a reason that the comparison with similar stocks does not remove.

| Difference between both fifths in 63 sessions, before costs | It passes with a hidden swing of 1% | It passes with a hidden swing of 2% |
| --- | --- | --- |
| None | 0% | 0% |
| 0.5% | 11% | 8% |
| 0.75% | 40% | 23% |
| 1% | 76% | 46% |
| 1.25% | 95% | 72% |
| 1.5% | 100% | 89% |

The difference published for 2015 to 2025 is about 4% a year between thirds, so about 1% per 63 sessions. If it is still that large, the test finds it in roughly half to three quarters of the cases.

## Known limits

- Companies that left the market are missing, because the price source drops them. The research links heavy rewriting to later bankruptcies, so this probably hides part of the effect.
- Counting words sees no order, no numbers and no meaning. A merger changes many words for a good reason. A company can also announce bad news in familiar words.
- Some companies put most of their annual report into an attachment. Only the main document is compared.
- New accounting or disclosure rules change many reports at once. Ranking within one quarter removes most of that.
- A place within a quarter compares a report with some that came later in the same quarter. A real buyer would have to use the quarter before.
- After a company gets a new SEC number, its first year has no earlier report to compare with.
- A company's industry is today's, and so are the name and code by which funds are recognized. Some closed-end funds are not recognized. They publish no such reports, so they are never bought, but they can count as similar stocks.
- Costs are assumed by trading group.
- The word counter was tried on about 90 real reports from public test collections before this plan was fixed. No return was looked at.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/changes changes-collect
uv run --frozen python -m archer.events runs/changes changes-prices
uv run --frozen python -m archer.events runs/changes changes-compare
uv run --frozen python -m archer.events runs/changes changes-measure
```

Comparing downloads about 75,000 reports and takes about five hours. It can be stopped and repeated. The [private runner](../decisions/0019-waiting-jobs.md) does it in pieces.

## Result

**Inconclusive.** Run once on December 27, 2026, with prices through December 17, 2026. Input fingerprint `72eb7a2a15ba`. After costs, companies that changed their reports least did not do better than those that changed them most. Before costs, of about 0.35%, they were 0.16% ahead, which is well inside the range of luck.

| Least changed fifth minus most changed fifth, 63 sessions, after costs | Average | 95% range | Reports |
| --- | --- | --- | --- |
| **Compared with similar stocks** | **−0.18%** | −1.72% to +0.94% | 58,294 |
| Compared with the trading group alone | −0.27% | −2.26% to +1.35% | 58,294 |
| Reports before 2021 | −1.44% | −4.62% to +0.41% | 21,905 |
| Reports from 2021 on | +0.57% | −0.68% to +1.49% | 36,389 |

Shuffled scores, traded for free, did as well in 80% of the draws, where at most 2.5% are allowed.

| Side result | Average | 95% range |
| --- | --- | --- |
| Large stocks | −0.41% | −1.90% to +0.75% |
| Middle | +0.06% | −1.59% to +1.49% |
| Annual reports | −0.02% | −1.21% to +1.02% |
| Quarterly reports | −0.28% | −2.12% to +1.01% |
| 21 sessions | −0.35% | −0.75% to +0.03% |
| How often each word occurs, as the measure | −0.14% | −1.42% to +0.76% |

**What to make of it.**

- By the [plan](#plan), nothing is built on it and no AI is paid for it. New reports can be scored every night, on paper.
- The range is wide, although it holds 58,294 reports. Reports of the same weeks move together, so more of them add little. That became a rule of the [idea checker](../ideas.md#how-it-knows-what-a-test-can-see).
- An effect of up to 0.9% in 63 sessions after costs is still inside the range. The test only says that none showed.
- Of 60,359 reports that should have a score, 6 could not be read.
