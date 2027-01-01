# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Typed investment proposals, deterministic single-asset risk review, paper ledgers and portfolio comparisons with next-open fills.
- Fixed investment profiles, daily data checks, local inspection and dated equity membership replay ([#6](https://github.com/danieldiazde/archer/pull/6), [#7](https://github.com/danieldiazde/archer/pull/7), [#8](https://github.com/danieldiazde/archer/pull/8)).
- [MXN accounting](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/capital.md) for conversion costs, expenses and opportunity cost against an outside account.
- [Registered comparisons](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/experiments.md) with local research history, cost scenarios and a separate [synthetic research benchmark](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/research-benchmark.md).
- [Core ETF study](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/core.md) and on-demand prospective decisions for five paper portfolios.
- [Project vision](docs/vision.md), [current handoff](docs/roadmap.md), [research protocol](docs/research-principles.md), [decision records](docs/decisions/README.md) and contribution checks.
- [Verification checks](docs/verification.md) that compare settlement with a second calculation on generated portfolios and confirm that tests catch planted bugs, weekly and when money code changes.
- [Forecast log](docs/forecast-log.md) for versioned variance and return forecasts, locked before the outcome and scored on matched questions. It includes a stronger volatility baseline and a first pair of return forecasts.
- The forecast log has a scheduled runner in a private repository ([decision 0014](docs/decisions/0014-forecast-host.md)).
- A reader for dated SEC filings, and a [registered study](docs/studies/ceo-departures.md) of returns after chief executive departures. No result yet.
- A [registered study](docs/studies/earnings-drift.md) of price drift after earnings, now the main one, and a [stopping rule](docs/decisions/0015-stopping-rule.md) for the end of 2027. No result yet.
- A [reader for earnings releases](docs/decisions/0016-release-reader.md) that fills in a fixed checklist, checks its quotes and keeps to a monthly spending limit. The forecast log now ranks new releases with it and with a simple rule, side by side. Tested without real filings or model calls.
- Daily forecasts use the closing quote while the newest close is still blank. The SEC feed is read as UTC, which it is. The earnings study is revised before any result, and the reader's quote check ignores signs in tables.
- A [registered study](docs/studies/crowd-jumps.md) of jumps on heavy trading without company news. It passed: they did worse than similar stocks over the next month.
- A [repeat on other companies](docs/studies/crowd-jumps-repeat.md), inconclusive with a data fault, and a [nightly crowd warning](docs/forecast-log.md#crowd-warnings) scored a month later.
- A registered study of [late filing notices](docs/studies/late-filings.md#result). After a first notice, stocks did 4.7% worse than others over three months. It passed, but against an unfair comparison: the other companies were chosen from those that are large today.
- A registered [fair repeat](docs/studies/late-filings-fair.md) of that study. Both sides come from the same list, each late company is compared with similar stocks, and the years 2004 to 2014 are added. It is [inconclusive](docs/studies/late-filings-fair.md#result): the loss is there since 2015, 3.55% in three months, and did not repeat in the older years.
- New late reports are [logged every night](docs/forecast-log.md#late-reports) on paper and compared with similar stocks three months later. A stock that disappears keeps its last known result.
- A list of the [stocks that surprised most](docs/company-table.md#the-biggest-surprises) against similar ones, with what each company had filed before. It gives ideas and tests nothing.
- [How Archer builds](docs/building.md): eight steps from an idea to a result, a [template](docs/studies/template.md) for plans, and a test that checks every plan.
- A [rule for broken prices](docs/studies/crowd-jumps-revision.md#the-rule), such as new shares after a bankruptcy. With it, the first crowd study still passes and its repeat shows nothing, so the signal is not confirmed.
- A [company table](docs/company-table.md) of all liquid US companies with prices and reported figures as known on one day. Stocks become the universe and ETFs the benchmark ([decision 0017](docs/decisions/0017-stock-universe.md)).
- A [stock score](docs/stock-score.md) with one fixed formula, locked every four weeks and compared with an index fund and with all other companies. Stocks that leave the market keep their last known result. Not started on real data.
- A working rule: say whether a change brings [new information](docs/roadmap.md#new-information-first) or handles known information better, and prefer the first.
- `check-prices` lists sudden changes in a study's frozen prices.
- A [test of the AI reader on releases it has never seen](docs/studies/unseen-releases.md#result), registered in two seasons. The model was trained up to June 30, 2026, so releases from July on are new to it. The first season gave no clear answer.
- A registered [test of the same answers, bought at the first open](docs/studies/unseen-first-open.md) after a release. The idea came from a side result of the first season, and the second season decides. It costs nothing extra.
- A season's first batch of releases holds 25. Nothing more is sent while fewer than 90% of the finished requests have a readable reply, so a reader that is broken from the start costs cents instead of dollars.
- The second season of the AI test starts on January 12, 2027, when it holds releases from ten weeks instead of eight. It gets more of the money in January and less in February, inside the same $5 a month.
- Old releases are read in batches at half the price. An interrupted run does not pay twice.
- The AI reader accepts a bare null as "the release does not say", which nearly half of its first real replies used. Replies that were refused for this are read again, without asking or paying for them again.
- One [common test](docs/bench.md) for every new idea about stocks. It compares with similar stocks, counts costs, checks the result against chance in two ways, and shows how many ideas were tried.
- A nightly search for [small buyback offers](docs/studies/small-offers.md#result) that favor holders of fewer than 100 shares, logged on paper, and a registered look back. It is inconclusive: 17 offers in twelve years made about $17 each.
- A [paper portfolio](docs/paper-portfolio.md) of 40 stocks that follows the stock score inside [fixed limits](docs/decisions/0018-paper-portfolio.md) and is compared with an index fund after costs.
- A [registered study](docs/studies/report-changes.md) of companies that rewrite their reports. It counts the words that each annual and quarterly report shares with the one from a year earlier. No AI and no cost.
- [A merge starts the waiting jobs](docs/decisions/0019-waiting-jobs.md) of the private runner, and they restart themselves after an outage.
- The [earnings study](docs/studies/earnings-drift.md#result) failed. Buying after a strong price reaction earned nothing before costs.

- A [market gauge](docs/gauge.md): how likely a large fall of the US market is in the next day, week and month, compared with usual. It never says which way the market goes. A [registered study](docs/studies/market-signs.md) asks whether three more option prices make it better. No result yet.
- An [exam for research agents](docs/exam.md): 30 tasks with a right answer, graded by code, to compare agents before one of them looks for ideas. The rules were fixed before any agent sat it.
- A nightly [watch for new listings](docs/listings.md): first price, money raised, lock-up and first report of every company that goes public, and what 45 years of listings show.
- The [study of three more signs](docs/studies/market-signs.md#result) for the size of market moves passed: the forecast for a week became 4.4% better. It is no signal to trade, and the nightly log does not use it yet.
- [Tests from a form](docs/test-forms.md). An idea about SEC filings is one short file, and the same code finds its cases, judges them in 2004 to 2014 and opens the years since 2015 only for what passed. A [catalogue](docs/test-forms.md#the-catalogue-of-cases) counts the cases of every kind of filing. The [first form](docs/studies/filing-sweep.md) holds 27 kinds. A reason to buy is never more than a lead, because companies that are gone are missing. Before any result, the search was cut at the last price of 2014, and the catalogue learned to tell usable cases from candidates and to count filings that come together once. It is [inconclusive](docs/studies/filing-sweep.md#result): one kind passed the older years and did not repeat.
- An [idea checker](docs/ideas.md#the-checker). It asks each idea whether enough unseen cases exist, what is left of the effect after costs, and whether a test could see that. It is fitted to our finished studies and never looks at a result.
- The facts for a [weekly briefing](docs/ideas.md#the-briefing): busy kinds of SEC filings, forecast errors that lean one way, and side results of finished studies. Each part says how much luck alone would bring.
- The [result of the rewritten reports](docs/studies/report-changes.md#result): inconclusive. Companies that changed their reports least did 0.18% worse than those that changed them most, after costs.
- A [health check](docs/verification.md#keep-it-healthy) on every push. It follows the code from the commands that really run and fails when something is never reached.

### Removed

- Everything that nothing runs: the paper books of six ETFs, the July forecast study and its reports, the first strategy and portfolio code, the peso accounts and the synthetic research benchmark. That was about half of the code. The nightly forecasts answer exactly as before. [Earlier work](docs/earlier-work.md) says where to find each part.
- A registered [test of world news](docs/studies/foreign-sales.md) through a map of who sells where. It uses a free table of foreign sales since 2011 and funds that stand for each country. No AI and no guess about an event is needed. It ran on December 30, 2026 and gave no clear answer: +0.29% in a month before costs, with a range that begins just below zero, and −0.26% after costs. Nothing is built on it.
- The common test can leave out the costs, to ask [what a signal knows](docs/decisions/0022-team.md) before asking whether it pays alone. Only what is left after costs can pass.

### Changed

- A registered [test of similar companies](docs/studies/similar-companies.md). The likeness comes from the words with which each company describes its business in its annual report. The years up to 2021, which other studies saw, come first. The later ones are opened only if the map works there. Not run yet.
- A plan for a [test of new rivals](docs/studies/new-rivals.md): do the companies most like a new listing fall in the month after it? Not built yet.
- Every [large or named new listing](docs/listings.md#the-watch) is put on the same map, so the status page names the listed companies most like it.
- The [idea checker](docs/ideas.md#the-checker) asks two questions, like every new study: could a test show that the sign pays alone, and could it show that the sign knows something? The new answer `team` stands for the second one, and only a ranking of many stocks can get it. Every idea names in one word [why the price is slow](docs/ideas.md#different-reasons), because a team needs three different reasons.
- The [company table](docs/company-table.md) checks each share count against the public float that companies report, leaves out funds, joins the figures of a company that changed its number, and is compared with published market values before a score relies on it. It accepts every stock exchange, so companies on the new Texas Stock Exchange are no longer missing. The first real table held clear errors.
- Requests to the SEC wait longer and are repeated after a gateway time-out. A page that keeps failing is read from the full filing.
- Following the stock score no longer stops at a stock without a first price, and a price file is only used once it is complete.
- Each planted bug names the test that should notice it, so the whole check ends before its time limit again. A quick test on every push shows entries that no longer fit the code.
- Archer now requires Python 3.14. CI takes its version from `.python-version`, which already selected 3.14 locally. The frozen [v0.2-forecast](https://github.com/danieldiazde/archer/tree/v0.2-forecast) study keeps its original environment.
- The core paper series logs small vendor price revisions and holds material ones for explicit review. It previously stopped on any difference ([decision 0010](docs/decisions/0010-revisions.md)).
- Expanded the [working instructions](AGENTS.md) with task-specific sources, operating modes, failure handling and repository health rules for comments, dead code and merged branches.
- Consolidated ingestion and forecast loading and clarified operating boundaries ([#9](https://github.com/danieldiazde/archer/pull/9)).
- Moved the original forecast study and its reproduction guide to [dedicated documentation](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/forecast.md). The historical [v0.2-forecast](https://github.com/danieldiazde/archer/tree/v0.2-forecast) tag remains a research snapshot.

[Unreleased]: https://github.com/danieldiazde/archer/compare/v0.2-forecast...main
