# Do stocks follow when the companies most like them have just moved?

Registered December 31, 2026, before collecting any report or price, or computing any result.

## Question

Rocket Lab and SpaceX both launch rockets. If one of them jumps this month, does the other one catch up in the next month?

Everyone sees that pair. But 2,000 companies have two million pairs, and most of them are in no news story and in no common industry list. If prices are slow, they should be slow there.

What would Archer know here that the price does not show yet? Who is like whom. Every company describes its own business once a year, in its annual report. Two companies that use the same rare words do similar things, whatever their industry code says. Each description is public. The map of all pairs has to be built.

The same map can answer other questions later. One is who should worry when a new rival such as OpenAI comes to the stock market. That question needs [its own plan](#the-map-and-new-listings).

## What is known

| Source | Finding |
| --- | --- |
| [Hoberg and Phillips](https://www.cambridge.org/core/services/aop-cambridge-core/content/view/6E04891A7AD30C24C21CBDE37EC06BF4/S0022109018000479a.pdf/text-based-industry-momentum.pdf) | They built this map from the same part of the annual report. From 1997 to 2012, stocks followed similar companies, most of all those that the usual industry codes do not connect. Costs are not discussed in the part that was read |
| [Breitung and Müller, version of 2023](https://afajof.org/management/viewp.php?n=56588) | The closest study: fifths of US stocks by last month's move of the most similar 1%, held for a month, from 1996 to 2021. After the usual risk factors the gap was 1.67% a month with the map of Hoberg and Phillips, 0.63% with simple word counts of short descriptions, and 0.90% among larger stocks. Stocks count equally and costs are not on the page |
| [Lee and others](https://alphaarchitect.com/technological-links-and-predictable-returns/) | Similar patents instead of similar words, 1963 to 2012: 1.17% a month between tenths, and 0.69% if large companies weigh more. Before costs |
| [Bekkerman and others](https://ideas.repec.org/a/oup/rasset/v13y2023i1p99-145..html) | The texts of patents: 1.29% a month. The simpler patent classes no longer worked as well |
| Against it: [Ali and Hirshleifer](https://www.nber.org/system/files/working_papers/w25201/revisions/w25201.rev0.pdf) | Once you know which companies share the same analysts, patents and most other links add nothing. They did not test this map |

**Why words and not patents.** The idea began with patents. The tables of new patents now need an [account at the patent office](https://github.com/puntolabs/innovation-in-production), the [free table with stock names](https://zenodo.org/records/13619821) ends in 2021, and most companies have no patents. Every US company with an annual report describes its business.

**What the checker says.** The [idea checker](../ideas.md#the-checker) has only five unseen years here, because the closest study ends in 2021. With the 0.90% of larger stocks it answers `log`: about three more years are needed to see half of it. With 1.67% it answers `team`. The owner asked for the test. So this plan uses the known years as a [first gate](#plan), and the unseen years are opened only behind it.

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Every company on the SEC's list with a stock exchange, one ticker each, without funds and without blank check companies (industry code 6770), which have no business yet. Its stock has to have traded at least $2 million on a usual day at some time |
| Reports | Annual reports on form 10-K, published from January 1, 2012. Corrected versions are ignored, and for each period the first filing counts. A report counts from the minute it is public until a newer one replaces it, at most 460 days. It is read only if its stock traded at least $2 million on a usual day at the end of a quarter in that time |
| Description | The part "Business" (Item 1) of the main document: from its heading to the heading of the next item or of the risk factors. The first part with at least 200 different words counts, because the table of contents has the same headings with little between them. Parts that a reader cannot see are removed first. Without such a part there is no description |
| Words | Runs of at least three letters, in lower case. Each different word counts once. Words that only one company uses, or more than a quarter of them, are left out, separately for every map |
| Similar | The number of common words, divided by the square root of the product of both numbers of words (the cosine). Words that were left out count nowhere. From this, the other company's usual likeness is subtracted: the median of its likeness to all others. Otherwise long descriptions, which share some words with everyone, would be on every list |
| Linked | For each company, the 1% of the others that are most similar to it, and at least three. With 2,500 companies that is 25. Two companies that file the same report are never linked, and neither are two without a common word |
| Map | Drawn on the last session of March, June, September and December, from the reports that count at that close. It is used until the next one |
| Signal | At the close of the last session of each month: the plain average of what a company's linked companies earned in the last 21 sessions. Only linked companies that trade at least $2 million on a usual day count, and there have to be three |
| Return | From the next open to the close 21 or 63 sessions later |
| Comparison | **Similar stocks** of the [common test](../bench.md): same industry and trading group, similar trading size, trend, last month and volatility. So a move of the whole industry does not count, and neither does the stock's own last month |
| Test | The common test, kind `ranking`: the fifth whose linked companies did best against the fifth whose did worst, within each trading group and month |
| Costs | By trading group, for both sides. They are left out only where the table says so |
| Prices | From January 3, 2011, frozen once |
| Stops | Nothing is judged if more than 15% of the reports have no description, if more than 2% of the reports or of the companies' pages do not load, if more than 15% of the companies have no prices, or if a month has fewer than 500 signals on average |

The years are used in two steps.

1. **Known years, January 2013 to September 2021.** The published studies saw them. They end in September, so that no return of theirs reaches into 2022. The question is only whether our map shows here what others measured: the gap over 21 sessions, before costs. If the whole 95% range is not above zero, or shuffled signals do as well in more than 2.5% of the draws, the test ends and the later years stay closed.
2. **Unseen years, from January 2022.** They get the [two questions](../decisions/0022-team.md) of every ranking.
   - **Does it know something?** The gap over 21 sessions, before costs.
   - **Does it pay alone?** The gap over 63 sessions, after the costs of both sides.

**It passes** if the answer to both questions in step 2 is yes, by the same limits as in step 1, and the second gap is above zero both before and from July 1, 2024. **It fails** if the whole range of the first question is below 0.25%, in step 1 or in step 2. Anything else is inconclusive. An inconclusive result says whether the sign knows something.

Reported as well, without a vote: how long the descriptions are, how often the most popular company is linked, and how many links stay within an industry, all for the last map. And only for the steps that were opened: the first question over 5 and 63 sessions, the second over 21, both without the comparison with similar stocks, and only with linked companies **from another industry**.

**Changed later on December 31, 2026, after an independent review and before any report or price was collected.** The first rule linked the most similar 1% of all pairs, as the closest study did. On 84 real companies, without any price, long descriptions looked similar to everyone: the average likeness of a company followed its number of words almost exactly (0.94). A few industries with many companies could also have taken most of the links. So now every company gets its own list, and the usual likeness is subtracted. The first long part counts instead of the longest, because a later sentence can begin with the same item. Blank check companies are left out. The known years end three months earlier. The questions, the horizons and the rule for pass and fail did not change.

## What each result means

| Result | What follows |
| --- | --- |
| Pass | The signal is written down every month before the open, on paper. After 12 months it is judged again, and only then may a paper portfolio use it |
| Inconclusive | If it knows something in step 2, it gets a place in the [team test](../decisions/0022-team.md) and is written down every month, on paper. If not, no signal is built on it |
| Fail | The idea that stocks follow similar companies is dropped. No map from patents is built, and no AI is paid to draw a better one |

The map itself stays useful in any case, because it says who is like whom. It is no signal.

### The map and new listings

SpaceX and Anthropic went public in 2026, and OpenAI may follow. Their prospectuses describe the business in the same way as an annual report. So after the test, the nightly watch puts every followed [new listing](../listings.md) on the last map that raised at least $1 billion or that the owner named. It writes down the ten most similar companies. No return is looked at, and nothing is bought or avoided.

What new rivals do to the prices of similar companies is a question of its own. [One study](https://leeds-faculty.colorado.edu/bhagat/newgamein%20townipos.pdf) found that competitors fall when a large listing is completed and rise when one is called off. It needs a plan, a checker's answer and its own row in the [list of attempts](../decisions/0015-stopping-rule.md#attempts-so-far).

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | Both fifths come from the same map, month and trading group. Only last month's move of the linked companies decides the side |
| Does the choice know the future? | The list of companies is today's, so those that left the market are missing on both sides, and among the linked companies. The words, the map and the moves were public at each close |
| How else do the sides differ? | Companies with hot neighbors are often in hot industries and rose themselves. The comparison takes out industry, trend and last month. What several industries share is only partly removed |

## What it can detect

From 150 invented markets per line, with a fast stand-in for the common test: 2,200 companies in groups of ten similar ones, 108 known and 57 unseen months (the plan now has 105 known ones and 56 or 57 unseen ones), a spread per stock of 9%, 12% and 15% a month, and costs that take about 0.55% from the gap. A hidden taste means that the market also likes or dislikes the whole best fifth by a random amount of that size each month. Nobody knows how large it is, so three sizes are shown: none, 1% and 2% a month. In the [last study](foreign-sales.md#result) the gap swung by about 2% a month in all.

| True gap before costs, in one month and in three | Step 2 is opened | It knows something | It passes | It fails |
| --- | --- | --- | --- | --- |
| None | 2%, 4%, 2% | 0%, 0%, 0% | 0%, 0%, 0% | 91%, 54%, 20% |
| 0.30% and 0.50% | 97%, 61%, 31% | 78%, 21%, 5% | 1%, 3%, 1% | 1%, 5%, 3% |
| 0.45% and 0.77% | 100%, 92%, 59% | 98%, 67%, 19% | 31%, 11%, 4% | 0%, 1%, 1% |
| 0.60% and 1.02% | 100%, 99%, 88% | 100%, 93%, 50% | 74%, 38%, 10% | 0%, 0%, 0% |
| 0.90% and 1.53% | 100%, 100%, 99% | 100%, 100%, 85% | 99%, 88%, 53% | 0%, 0%, 0% |
| 1.25% and 2.10% | 100%, 100%, 100% | 100%, 100%, 99% | 100%, 99%, 81% | 0%, 0%, 0% |

So the test sees the published gap clearly. Half of it, the 0.45%, it may well miss. The stand-in does not ask for a positive gap before and from July 2024, so the real test passes a little less often.

## Known limits

- **Companies that left the market are missing.** Free price sources drop them. A company whose rivals went bankrupt looks here as if it had fewer rivals.
- Companies choose their own words, and lawyers copy them. Two banks look more alike than two makers of robots.
- Every company gets a list, also one that does something unique. Its links then mean little: among 84 real companies, Exxon's list held Texas Instruments. That weakens the signal.
- Foreign companies with other yearly forms (20-F, 40-F) have no 10-K and are missing. So are large companies whose 10-K only points to other pages: 9 of 122 real reports, among them those of Citigroup, General Electric, Intel and McDonald's.
- A company that was a blank check company before it bought a real business has old reports that say little. Its first years are on the map.
- The map says who is alike, and not who sells to whom.
- Finding the part "Business" in old and unusual reports can go wrong. The number without a description is reported.
- A company's industry is today's.
- Costs are assumed by trading group.
- The simulation gives every company nine similar ones, and all of them really are similar. So its table is somewhat too hopeful.
- Two companies that file one report together can both be on a third one's list, and then count twice.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/similar similar-collect
uv run --frozen python -m archer.events runs/similar similar-prices
uv run --frozen python -m archer.events runs/similar similar-read
uv run --frozen python -m archer.events runs/similar similar-measure
```

Reading downloads about 25,000 annual reports and takes a few hours. It can be stopped and repeated. The [private runner](../decisions/0019-waiting-jobs.md) does it once after the merge. It keeps the words of every description, so that a later test of the same map reads no report again.

## Result

Not run yet.
