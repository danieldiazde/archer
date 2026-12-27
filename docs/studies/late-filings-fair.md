# Do late companies still do worse in a fair comparison?

Registered December 25, 2026, after the [first study](late-filings.md) passed and before computing any new average.

## Question

The first study found that stocks did 4.7% worse than others in the three months after a company said that its report would be late. Its comparison was not fair.

- **Late companies** came from the SEC's whole list of companies with a ticker.
- **Companies to compare with** were every third one of the first 3,885 on that list. The list is sorted by today's market value, and the smallest of them was worth about $240 million in December 2026.

So the yardstick held companies that are still large today, which means that they did well since. In December 2026, 86% of them still traded more than $2 million a day, against 28% of the late companies. In a simulation where a notice means nothing, this choice alone produced a loss of 0.7% to 1.5%, and up to 3% in small stocks.

Two questions follow.

1. **Is the loss real?** Do the same notices still go with a loss when both sides come from the same list, and each late company is compared with similar stocks?
2. **Does it repeat?** Does the same loss appear from 2004 to 2014, years that no study here has looked at?

The first question looks at the same notices again, so it can only take the first pass away. New evidence comes from the second one alone.

This can add new information only if the notice says more than the price already shows. Late companies have often been falling, and falling stocks tend to do worse anyway.

## What is known

| Source | Finding |
| --- | --- |
| [Bartov and Konchitchki (2017)](https://faculty.haas.berkeley.edu/yaniv/files/Papers_Publications/SEC-Filings-Regulatory-Deadlines-Capital-Market-Consequences_Bartov-Konchitchki_AH.pdf) | 2,115 first notices for periods from 2000 to 2008. After the first reaction, the stocks lost about 5% more than expected in 60 trading days. So others have already looked at part of the second period |
| [First study](late-filings.md#result) | 521 notices from 2015 to 2026: −4.68%, range −8.30% to −1.20%, with the unfair comparison |

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Every company on the SEC's ticker list that filed a 10-K or 10-Q since 2003, on both sides of the comparison. Recognized funds are left out |
| Notices | Every NT 10-K and NT 10-Q in the SEC's quarterly index by one of these companies |
| First notice | A notice within 365 days of the company's previous one is ignored |
| Return | From the first open after the filing date to the close 63 sessions later |
| Stocks | At least $2 million traded a day at the time, in the three usual [trading groups](../bench.md) |
| Comparison | [Similar stocks](../bench.md#comparing-with-similar-stocks): trading group, industry, trend, last month, volatility and usual trading |
| Test | The common test, kind `avoid`, with 0.75% as the smallest loss that matters |
| First part | Notices from January 1, 2015 to the last frozen price |
| Second part | Notices from January 1, 2004 to December 31, 2014 |
| Prices | Frozen once, from December 2, 2002. The [rule for broken prices](crowd-jumps-revision.md#the-rule) applies |
| Stops | Nothing is judged before a person has looked if the list holds fewer than 4,000 such companies, if more than 15% of the late companies or more than 15% of the others have no prices, if more than 2% of the companies have no usable page at the SEC, or if the first part has fewer than 300 usable notices. The first study had 521. This row was added on December 26, 2026, before any data was collected |

Each part gets the common test's own verdict: pass, fail or inconclusive. Together they mean:

- **It passes** if both parts pass.
- **It fails** if the first part does not pass. Then the loss of the first study cannot be told from its unfair comparison.
- **It is inconclusive** if only the first part passes.

These results are secondary and cannot rescue the main ones: 5 and 21 sessions, each trading group, before and from 2021, annual against quarterly notices, and the first part with the plain comparison by trading group, now with the same list on both sides. The last one shows how much of the first result came from the unfair choice.

## What each result means

| Result | What follows |
| --- | --- |
| Pass | The first signal of Archer's own that repeated. Leaving such stocks out of the paper portfolio, and a paper bet against them, each get their own plan |
| Inconclusive | The notice says something in recent years, but it has not repeated. Nothing is built on it. The nightly log of new notices is the next test |
| Fail | The pass of the first study is withdrawn. The nightly log goes on because it costs nothing, and no more work goes into the idea |

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | Both from the SEC's ticker list, by the same rule: a 10-K or 10-Q since 2003 and enough trading at the time |
| Does the choice know the future? | The list is today's, for both sides. It holds only companies that still exist, which is a limit and not an advantage for one side by design. Trading groups and all facts about a stock use only earlier prices |
| How else do the sides differ? | Late companies are smaller, move more and have often been falling. The comparison with similar stocks takes out what goes along with these facts. Trouble that shows in no price and no industry stays in, and that is what the test looks for |

**Can it invent a loss?** Checked with invented markets in which small, shaky and falling companies are late more often, and in which only companies that survive to the end are seen. The notice itself means nothing there. A minus is a loss.

| Invented market | First part shows | Second part shows | Both parts pass |
| --- | --- | --- | --- |
| Falling stocks go on falling a little, 300 markets | +0.7% | +0.9% | never |
| The same, built in another way, 30 markets | −0.3% | −0.3% | not measured |
| Only the weakest tenth goes on falling, 175 markets | +0.3% | +0.7% | never |
| The least friendly case: companies vanish for no reason, and falling stocks fall further, 75 markets | −0.5% | −0.3% | once |

So it can invent a few tenths of a percent, and a pass by accident in both parts is very unlikely. In the least friendly case one part alone passed by accident more often, the first in 7% of the markets and the second in 9%. This check was added on December 26, 2026, before any data was collected.

## What it can detect

From 500 invented markets per line, judged by the common test itself. Each market has 240 stocks with rare large moves, late companies move 25% more than others, and notices come in waves after each deadline. A return over three months then has a spread of about 33% per notice. In the first study it was 34%. The first part has 520 notices. For the second part, 250 is a guess.

| Extra loss in three months | First part passes | Second part passes | Both pass |
| --- | --- | --- | --- |
| None | 4% | 3% | 0.1% |
| 1.5% | 20% | 12% | 2% |
| 3% | 52% | 31% | 16% |
| 4.5% | 84% | 58% | 49% |
| 6% | 96% | 80% | 77% |

So a loss as large as the first study found would most likely pass the first part. The second part is then close to a coin toss, because there are few old notices. A loss of 3% or less can easily be missed.

**A true loss looks smaller than it is**, because only survivors are seen. In 120 invented markets with a true loss of 5%, the study showed 3.9% and 3.6%. The first part passed in 80% of them, the second in 54%, and both in 45%.

## Known limits

- **Missing failures.** Companies without a ticker today are missing on both sides. Late companies fail more often, so the true loss is probably larger. This makes a pass cautious. The older the year, the more companies are missing. The report counts them for each year.
- **Today's facts.** A company's industry, and the name and code by which funds are recognized, are today's.
- **Survivors only.** A risky company that is still listed twenty years later did better than one could expect at the time. That hides part of a real loss, mostly in the second part. So a second part without a loss says little.
- **Odd old prices.** The source restates old prices after every split. A stock with many reverse splits can show no usable old prices, and drops out on either side.
- **The index has no hour.** Waiting for the next day's open is always late enough.
- **Someone else has looked.** The published study covers part of 2004 to 2008. The second part is new for Archer, but not for everyone.
- It says which stocks to avoid. Betting against them needs borrowed shares, whose price is not known here.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/late-fair fair-collect
uv run --frozen python -m archer.events runs/late-fair fair-prices
uv run --frozen python -m archer.events runs/late-fair fair-companies
uv run --frozen python -m archer.events runs/late-fair fair-measure
```

`filings.jsonl` holds the notices and `companies.jsonl` the companies. `coverage.json` counts late companies that are missing today. `events.csv.gz` shows what each stock did after its notice, and `sudden.json.gz` lists every sudden price change, so that an odd price can be found later.

## Result

**Inconclusive.** Run once on December 26, 2026, with prices through December 17, 2026. Input fingerprint `9e7280d00c0a`. The loss is there in recent years, also in a fair comparison. It did not repeat in the older ones.

| 63 sessions, compared with similar stocks | First part, 2015 to 2026 | Second part, 2004 to 2014 |
| --- | --- | --- |
| **All first notices** | **−3.55%** | **−0.80%** |
| 95% range | −6.31% to −1.09% | −3.14% to +2.28% |
| Random other stocks did as badly in | 0.04% of the draws | 19% of the draws |
| Notices used, of all first notices | 530 of 3,123 | 307 of 1,813 |
| Verdict of this part | Pass | Inconclusive |

So the unfair comparison made the loss of the first study larger, 4.68% instead of 3.55%, and did not invent it. Similar stocks do not explain it either: compared with the trading group alone, it is 3.51%.

| Side result, average after a notice | First part | Second part |
| --- | --- | --- |
| Large stocks | −2.41%, 82 notices | −0.08%, 46 notices |
| Middle | −1.54%, 192 notices | +4.31%, 101 notices |
| Small, $2 to $10 million a day | −5.43% (−9.24% to −1.73%), 256 notices | −4.23% (−6.81% to −1.18%), 160 notices |
| 5 sessions | −1.05% | −0.02% |
| 21 sessions | −0.56% | −0.89% |
| Annual reports | −1.56% | −0.38% |
| Quarterly reports | −6.02% | −1.22% |
| Compared with the trading group alone | −3.51% | −0.02% |
| Before 2021, and from 2021 on | −2.46%, −4.18% | |

**What to make of it.**

- By the [table above](#what-each-result-means), nothing is built on it. The nightly log goes on and is the next test.
- **Small stocks lost in both parts.** That fits the idea that fewer people watch them. But it is one of many cuts, chosen after seeing the numbers, so it is a question for the nightly log and no result.
- The second part could easily miss a real loss. With 307 notices it finds a loss of 3% [about one time in three](#what-it-can-detect), and a true loss looks smaller than it is, because only survivors are seen. Of the companies that were late in 2004, 234 of 2,921 are still listed.
- Most notices could not be used. Of the 3,123 first notices since 2015, 1,359 belong to stocks without prices or with too little trading at any time, and 1,224 to stocks that traded less than $2 million a day at that moment.
