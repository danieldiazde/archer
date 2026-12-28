# Current state and next steps

**Reviewed December 28, 2026 (Mexico City).** This is a dated snapshot. The private status page shows the latest runs.

**Where Archer stands.** The machinery runs by itself, and no idea is proven. After a company announces a late report, its stock did 3.55% worse than similar ones over three months. That holds since 2015 and [did not repeat](studies/late-filings-fair.md#result) for 2004 to 2014, so nothing is built on it. Of the other ideas, one failed, one passed and did not repeat, and one is too rare to matter. The [first season of the AI](studies/unseen-releases.md#result) gave no clear answer, and neither did [rewritten reports](studies/report-changes.md#result).

## Pick up the work

1. Read the [vision](vision.md) and the [working instructions](../AGENTS.md). Check `git status -sb`, recent merges, open pull requests and the [change log](../CHANGELOG.md). Follow the [setup and checks](../CONTRIBUTING.md).
2. Read [how Archer builds](building.md) before a new idea or a larger change.
3. Everything that has to survive a lost computer is in the private repository `archer-runs`: logs, tables, results, paid answers and the version that runs. Its status page says what ran and what waits.

## New information first

Every idea is one of two kinds. The second kind keeps Archer running and honest. Only the first can earn money. A public number is not new information just because Archer had not read it before.

| Could be new information | Handles known information better |
| --- | --- |
| What a model finds in the text of [earnings releases](studies/unseen-releases.md), quarterly reports and other filings | [Forecast log](forecast-log.md), [market gauge](gauge.md), the [common test](bench.md), status page, planted bugs and the health test |
| Companies that supply a growing trend, found by reading many filings together | [Company table](company-table.md) and [stock score](stock-score.md), built from numbers everyone has |
| Quiet signs that few people follow, such as [late filing notices](studies/late-filings-fair.md#result) and [how much a company rewrites its report](studies/report-changes.md#result) | [Portfolio limits](paper-portfolio.md), costs and paper accounting |
| Deals too small for large funds, such as [small buyback offers](studies/small-offers.md) | |

None of the first kind is proven. The second kind is close to complete, so new work should come from the first column. Every new idea about stocks is judged by the [common test](bench.md), and every attempt is counted.

**Stopping rule.** If no registered signal survives its costs in a historical test by December 31, 2027, drop the profit goal and keep Archer as a research project ([decision 0015](decisions/0015-stopping-rule.md)).

## Next, in this order

1. Read the first weekly briefing, and the ideas that the scout and the [checker](ideas.md) leave.
2. Read the second season of [unseen releases](studies/unseen-releases.md) in January 2027. It also decides [whether to buy at the first open](studies/unseen-first-open.md) after a release. By the [checker's arithmetic](ideas.md#what-it-says-about-our-own-past) two seasons can only show a large edge, so another unclear answer is likely.
3. Score new [rewritten reports](studies/report-changes.md#plan) every night, on paper, as its plan says.
4. Choose the next idea from the list below, or from what the weekly scout brings. The checker comes first.
1. Read the result of the [three market signs](studies/market-signs.md), and what the gauge said before the worst days.
2. Read the first weekly briefing, and the ideas that the scout and the [checker](ideas.md) leave.
3. Read the second season of [unseen releases](studies/unseen-releases.md) in January 2027. It also decides [whether to buy at the first open](studies/unseen-first-open.md) after a release. By the [checker's arithmetic](ideas.md#what-it-says-about-our-own-past) two seasons can only show a large edge, so another unclear answer is likely.
4. Read what the [first test from a form](studies/filing-sweep.md) says about 29 kinds of filings. If none of them says anything, single kinds are dropped, and Archer reads what filings say instead.
5. Score new [rewritten reports](studies/report-changes.md#plan) every night, on paper, as its plan says.
6. Choose the next idea from the list below, or from what the weekly scout brings. The checker comes first.

## Ideas without a plan yet

Before a plan, ask whether the data can answer the question at all. The [checker](ideas.md#the-checker) does that, and the [building guide](building.md) says what follows.

| Idea | State |
| --- | --- |
| Avoid companies that stay silent on their usual earnings day | [Stopped by the checker](ideas.md#the-first-new-idea) on December 27, 2026. It would warn earlier than a [late notice](studies/late-filings-fair.md#result), but a test would show the expected effect in only 36% of cases. The [evidence](https://anderson-review.ucla.edu/wp-content/uploads/2021/03/KPY_Timing-20191112.pdf) is mixed: companies that moved their date back trailed by 1.3% in the next month, and lateness alone showed nothing |
| Best ideas of patient hedge funds, from the [quarterly lists of holdings](https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets) (Form 13F) | Waits. Free tables since 2013. The lists are up to 45 days old when they appear, and the [evidence](https://spiral.imperial.ac.uk/entities/publication/59bae988-0303-450f-8b11-62ebe5d8cb03) ends in 2019 |
| Avoid banks whose home loans go bad faster than those of other banks | Waits. [Free figures](https://www.fdic.gov/bank-data-guide/quick-reference-table) each quarter since 2001, but only a few hundred listed banks |
| Buy companies whose signed orders grow faster than their sales | Stopped on December 26, 2026, before a plan was registered. The [old studies](https://core.ac.uk/download/300061983.pdf) claimed over 13% a year, and a [careful repeat](https://www.federalreserve.gov/econres/feds/files/2021-037pap.pdf) found 0.38% a month before costs. The figure exists only since 2018. Between fifths of larger stocks that would leave about 0.75% in three months, and in 4,000 simulated studies such a difference passed one time in ten |
| Avoid new listings from month 7 to month 24 | [Stopped by the checker](listings.md#why-there-is-no-test) on December 27, 2026: 45 years of tables show it, so hardly any unseen years are left. It can become a rule of the portfolio if the owner wants it |
| Repeat our best test on foreign stocks | Waits for a first signal that passes in the US. In a [study of 241 known patterns in 39 countries](https://econpapers.repec.org/RePEc:eee:jfinec:v:135:y:2020:i:1:p:213-230) only the US showed a reliable loss of strength after publication. First question: which country has free filings with exact dates, and prices that include companies that left |
| Slow trends in currencies, commodities and bonds | Waits. Short trends [stopped paying around 2009](https://www.alphaxiv.org/abs/2607.01550.md) and currencies suffered most, slow ones roughly held. With a few dozen markets a test needs decades, and it would spread risk more than add information |
| Positions of option dealers as a sign of rough days | Waits for [permission](https://squeezemetrics.com/monitor/terms) from the owner of the free history. A [careful test](https://tim.bai.uno/does-high-gex-mean-a-quiet-tomorrow-i-tested-it-once/) found little beyond the VIX |
| Purchases by company insiders (Form 4) | Rejected. In a [study of small companies](https://arxiv.org/abs/2602.06198) from 2018 to 2024, the reaction was over after two or three sessions, and Archer cannot be that fast |
| Which company sells to which | Rejected. The simple version [lost more than half its strength](https://arxiv.org/abs/2301.11394) after 2004 |
| Trades of members of Congress | Rejected. [Copying them](https://ieee-dataport.org/documents/does-congress-beat-market-returns-after-46000-congressional-stock-trades-2016-2026) from the public reports trailed the index from 2016 to 2026 |

## What works today, and where it ends

| Area | Works | Missing |
| --- | --- | --- |
| Stocks | A [table](company-table.md) of every US company that trades enough, checked against published values, and a [score](stock-score.md) for more than 2,000 of them | Companies that left the market. Free sources forget them, so every look back is somewhat too kind |
| New listings | A nightly [watch](listings.md) with first price, lock-up and first report, and a message when a named company files | Direct listings and split-off parts |
| Risk of the whole market | A [gauge](gauge.md) of how far the US market could fall in a day, a week and a month | [Three more signs](studies/market-signs.md#result) made the forecast for a week 4.4% better. They are not in the nightly log, by the owner's choice for now |
| Forecasts | A [log](forecast-log.md) of six funds, unusual jumps, late reports and earnings releases, filled every night | Months of outcomes |
| Paper portfolio | [40 stocks](paper-portfolio.md) inside [fixed limits](decisions/0018-paper-portfolio.md), from December 28, 2026 | A signal that has passed. Until then it only shows costs and mistakes |
| Studies | A weekly [briefing and an idea checker](ideas.md), eight steps, one [common test](bench.md), one list of attempts | An independent source of prices |
| AI | A [reader](decisions/0016-release-reader.md) for fixed questions, with a spending limit and a test on [releases it has never seen](studies/unseen-releases.md) | Proof that it knows more than the price. No memory of its own cases yet |
| Operation | Schedules, alarms, a status page and a check on real companies before each new version ([decision 0014](decisions/0014-forecast-host.md)) | A warning from outside if GitHub itself stops starting the runs |
| Checks | Tests, [planted bugs](verification.md) and a test that finds unused code | A regular review of what a test cannot see |

What Archer did before December 2026 is on one page, [earlier work](earlier-work.md).

## Later, only with evidence

1. A paper portfolio for the first signal that passes twice, next to one without it.
2. One change of the AI at a time, under a spending limit, against a portfolio without AI. Memory, exploration and several agents come after the reader has shown that it adds something.
3. Several strategies in one portfolio, first with a fixed split. Real money stays outside this list until a separate decision.

Update this page in the same pull request that changes a capability, a priority or an assumption. Name the day, the evidence, what is open and the next step that can be checked. Lasting choices belong in the [decision records](decisions/README.md).
