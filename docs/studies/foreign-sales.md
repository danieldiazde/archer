# Do US stocks follow slowly when the countries they sell to rise or fall?

Registered December 29, 2026, before collecting any price, or computing any result.

## Question

A US company earns a third of its money in Mexico. The Mexican market falls 10% in a month. Does the company's stock react fully in that month, or does it keep falling behind for weeks?

If it is slow, then world news can be used by someone who is never fast. Nobody has to guess what an event means. The market of the country has already said how bad it is. What remains is to know who earns money there.

What would Archer know here that the price does not show yet? The link between a place and a company. It stands in a table deep inside the annual report, and it means something only when it is put together with what happened in the place.

## What is known

| Source | Finding |
| --- | --- |
| [Huang, 2015](https://broad.msu.edu/app/uploads/2019/02/Thinking-Outside-the-Borders-V2.2_Xing-Huang.pdf) | US companies, 1990 to 2010. Those whose foreign industries did best beat those whose did worst by 0.80% in the next month, 0.76% when large companies count more. The gap grew to about 3% within a year and did not come back. Before costs |
| [Finke and Weigert](https://ux-tauri.unisg.ch/RePEc/usg/sfwpfi/WPF-1519.pdf) | 22 countries, 2001 to 2013. 0.77% a month in North America before costs, and 0.90% among its largest fifth. The link with the next three months was 1.7 times as strong as with the next month |
| [Jiao, 2020](https://www.aeaweb.org/conference/2020/preliminary/paper/66ADeR9h) | US companies held by funds that know the foreign country, 1999 to March 2015. Foreign news took about four months to arrive in the price |
| [Nguyen, 2011](https://www.ssrn.com/abstract=1921537) | The same idea with whole countries instead of foreign industries: 1.35% a month before costs. Only the summary was read |

**Against the idea.** Finke and Weigert also tried whole countries, as this study does. Beside the foreign industries they added nothing. No source looked at months after March 2015, at costs, or at free data. Published effects [lose about half](../ideas.md#what-research-says-about-ai-that-finds-ideas) of their size.

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Every company in the [table of foreign sales](https://github.com/nap0-leon/XBRL-Geography-Data) that is on the SEC's list with a stock exchange today |
| Table | Sales by country and region from annual reports, as first reported. Version `2a95471`, fingerprint `ec54b8e8…`, by Ahmed Ayman Ahmed, license CC BY 4.0. It holds no prices |
| Known from | The minute the SEC accepted the report. The newest report counts, for at most 460 days |
| Places | Each country or region has a [fund](#places) that trades in New York. Rows without a readable place count as unknown. Rows that the table marks as counted elsewhere, eliminations between segments and negative rows are left out |
| Unusable reports | A report counts as unknown as a whole if its rows add up to more than 105% of its sales, or if it names the US and nothing is left at home. Both mean that something was counted twice |
| Who counts | At least 10% of sales abroad in known places, and at most 10% of sales unknown |
| When | The close of the last session of each month |
| Signal | For each place, its share of the company's sales times what its fund earned beyond SPY in the last 21 sessions. Then the sum |
| Bought | At the next open |
| Return | What the stock earned beyond [similar stocks](../bench.md#comparing-with-similar-stocks) of the same table: trading group, industry, trend, last month, volatility and usual trading |
| Stocks | At least $2 million traded a day at the time, in the three usual [trading groups](../bench.md). Investment funds are left out |
| Test | The [common test](../bench.md), kind `ranking`: the best fifth against the worst fifth within one trading group and month. Every stock counts the same, so a month with more companies weighs more |
| Period | Months from April 2015 on, whose 63 sessions are over. No source above has seen them |
| Costs | By trading group, for both sides |
| Prices | From January 3, 2011, frozen once. The [rule for broken prices](crowd-jumps-revision.md#the-rule) applies |
| Stops | Nothing is judged if the table has another fingerprint, if more than 15% of the companies, more than five places or one of the ten largest places have no prices, if more than 2% of the companies have no usable page at the SEC, or if there are fewer than 100 months or on average fewer than 300 companies in a month |

Two questions are asked, in this order.

1. **Does it know something?** The gap between both fifths over 21 sessions, before costs.
2. **Does it pay alone?** The gap over 63 sessions, after the costs of both sides. The longer time pays the costs once and gives slow news time to arrive.

**It passes** if the answer to both is yes: the whole 95% range is above zero, and shuffled signals do as well in at most 2.5% of the draws. The gap of the second question also has to be above zero both before and from January 1, 2021. **It fails** if the whole range of the first question is below 0.25%. Anything else is inconclusive. An inconclusive result says whether the sign knows something.

Reported as well, without a vote: the first question over 5 and 63 sessions, the second over 21, both without the comparison with similar stocks, the months from January 2012 to March 2015, which the sources partly saw, the weights by foreign sales alone, and **big moves**. Those are the companies with at least 5% of their sales in the place of one fund that moved more than twice as far from SPY as usual. "Usual" is the spread of its 21-session moves in the 252 sessions before.

### Places

The rules were written on December 29, 2026 from the names in the table, without any price. What follows a word like "except" or "non" is not in the place.

| Row in the table | Fund |
| --- | --- |
| A country with its own fund | Argentina `ARGT`, Australia `EWA`, Austria `EWO`, Belgium `EWK`, Brazil `EWZ`, Canada `EWC`, Chile `ECH`, China `MCHI`, Denmark `EDEN`, Finland `EFNL`, France `EWQ`, Germany `EWG`, Greece `GREK`, Hong Kong `EWH`, India `INDA`, Indonesia `EIDO`, Ireland `EIRL`, Israel `EIS`, Italy `EWI`, Japan `EWJ`, Malaysia `EWM`, Mexico `EWW`, Netherlands `EWN`, New Zealand `ENZL`, Norway `NORW`, Peru `EPU`, Philippines `EPHE`, Poland `EPOL`, Qatar `QAT`, Saudi Arabia `KSA`, Singapore `EWS`, South Africa `EZA`, South Korea `EWY`, Spain `EWP`, Sweden `EWD`, Switzerland `EWL`, Taiwan `EWT`, Thailand `THD`, Turkey `TUR`, United Arab Emirates `UAE`, United Kingdom `EWU`, Vietnam `VNM` |
| Europe, also together with the Middle East and Africa | `VGK` |
| Asia and the Pacific | Half `VPL`, half `AAXJ` |
| Asia, Greater China | `AAXJ` |
| Latin, South and Central America, Caribbean | `ILF` |
| Middle East, Africa, emerging markets | `VWO` |
| The Americas without the US, because a row for it stands beside them or the name says so | Half `EWC`, half `ILF` |
| North America without the US, in the same way | `EWC` |
| Canada or Mexico in a name with another area | `EWC` or `EWW` |
| Everything foreign, the rest of the world | `VEU` |
| Other countries, beside a row for the US. Without one they could hold the US | `VEU` |
| The US with Puerto Rico, and North America or the Americas without a row for the US | Home, which moves the signal by nothing |
| Anything else | Unknown |

A place that names several areas gets an equal part of each.

**Changed later on December 29, 2026, after an independent review and before any price was collected.** The review read the names and rows of the real table. The first rules misread names with "except" and names that join the Americas with another area, in about 180 of 16,400 usable reports. In about 330 usable reports the rows added up to more than the sales, or the US was missing. The rule for unusable reports is new, and so is the limit of five lost places. "Usual" now needs all 252 sessions. The question, the test, the horizons and the rule for pass and fail did not change.

## What each result means

| Result | What follows |
| --- | --- |
| Pass | The signal is written down every month before the open, on paper. After the next 12 months it is judged again, and only then may a paper portfolio use it. An AI gets its own plan to add places, materials and customers that the table does not hold |
| Inconclusive | If it knows something, it gets a place in the [team test](../decisions/0022-team.md) and is written down every month, on paper. If not, nothing is built on it |
| Fail | The idea is dropped, and no AI is paid to make the map larger. World news then has to be tried in another way |

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | Both fifths come from the same table, month and trading group. Only the sum of place moves decides the side |
| Does the choice know the future? | Sales are as first reported and count from the minute they were public. The list holds today's companies on both sides. The rules of the table were tuned on numbers in reports, not on returns |
| How else do the sides differ? | In a month in which foreign markets beat the US, the best fifth holds companies that sell more abroad. The next month they share whatever foreign markets do then. This is luck of the period and not of the choice, so the range has to cover it, by drawing whole stretches of weeks |

## What it can detect

From 200 invented worlds per number, with a fast stand-in for the common test. The shares are the real ones as first read, for a random 62% of the companies, about 770 a month. Returns are invented, with a spread per stock of 9%, 12% and 15% a month, funds that move 3% to 5% a month from SPY, and stocks that react to them in the same month. The assumed costs take about 0.55% from the gap.

A hidden taste means that the market also likes or dislikes the whole best fifth by a random amount of that size each month. Nobody knows how large it is, so three sizes are shown: none, 1% and 2% a month.

| True gap before costs, in one month and in three | It knows something | It passes | It fails |
| --- | --- | --- | --- |
| None | 5%, 4%, 4% | 0%, 0%, 0% | 57%, 44%, 24% |
| 0.2% and 0.34% | 32%, 24%, 14% | 1%, 0%, 1% | 12%, 6%, 4% |
| 0.4% and 0.68% | 89%, 63%, 37% | 10%, 7%, 4% | 0%, 0%, 0% |
| 0.6% and 1.02% | 100%, 95%, 78% | 47%, 40%, 20% | 0%, 0%, 0% |
| 0.8% and 1.36% | 100%, 100%, 94% | 92%, 78%, 56% | 0%, 0%, 0% |

The published gap is the last line, and half of it the third one. The [idea checker](../ideas.md#how-it-knows-what-a-test-can-see) learned its noise from finished studies. By its arithmetic the first question shows the published gap in 96% of cases and half of it in 45%, and the second one shows them in 20% and 4%. So it says `stop` to a test that only asks whether the signal pays alone. The first question is the one that this study can answer.

## Known limits

- **Companies that left the market are missing** on both sides. Free price sources drop them.
- **Whole countries are coarse.** The strongest studies used the company's own industry abroad.
- A report whose minute the SEC's lists do not show is left out and counted.
- **Many reports are coarse too.** Only 47% name a foreign country. Much of the rest says Europe, Asia or other countries. A place such as Cuba almost never appears.
- Sales are not profits, and they say nothing about factories or suppliers.
- A fund that closed, such as those for Russia, is unknown.
- The funds are priced in dollars at the New York close, so they mix the market of a country with its currency. That is wanted, because the company's sales are worth less too.
- Costs are assumed by trading group.
- The table was made in 2026. Its author corrected 93 rows after an outside check, most of them wrong by a factor of 1,000.
- About 150 companies on the list sell nothing in the US. They are listed there, but their home is elsewhere.
- If foreign markets trail the US for years, companies with many foreign sales trail as well. The review found that such a steady trend adds about 0.04% to the first question and 0.13% to the same question over 63 sessions, without any slow reaction.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/foreign foreign-collect
uv run --frozen python -m archer.events runs/foreign foreign-prices
uv run --frozen python -m archer.events runs/foreign foreign-companies
uv run --frozen python -m archer.events runs/foreign foreign-measure
```

The [private runner](../decisions/0019-waiting-jobs.md) does the same once after the merge.

## Result

**Inconclusive, and it is not shown that the sign knows something.** Run once on December 30, 2026, with prices through December 21, 2026. Input fingerprint `c4b51c877549`. It covers 90,054 cases of 1,201 companies in 137 months, from April 2015 to August 2026.

| Best fifth minus worst fifth | Gap | 95% range | Shuffled signals did as well in |
| --- | --- | --- | --- |
| **Does it know something?** 21 sessions, before costs | **+0.29%** | −0.05% to 0.62% | 1.1% of the draws |
| **Does it pay alone?** 63 sessions, after costs | **−0.26%** | −0.87% to 0.40% | 86% |
| The second question before 2021 | −0.62% | −1.28% to 0.16% | 94% |
| The second question from 2021 on | −0.01% | −0.88% to 0.96% | 51% |

The first question needed a range entirely above zero, and it begins just below. A second calculation from the saved signals, written apart from the first one, gives +0.29% and −0.26% too.

| Without a vote | Gap | 95% range |
| --- | --- | --- |
| First question, 5 sessions | +0.10% | −0.07% to 0.28% |
| First question, 63 sessions | +0.24% | −0.37% to 0.89% |
| First question, large stocks | +0.38% | 0.02% to 0.74% |
| First question, middle stocks | −0.09% | −0.54% to 0.37% |
| First question, small stocks | +0.71% | 0.00% to 1.43% |
| First question, only after big moves | +0.33% | −1.04% to 1.53% |
| First question, January 2012 to March 2015 | +0.47% | −0.07% to 0.96% |

**What to make of it.**

- By the [table above](#what-each-result-means), nothing is built on it: no place in the team, no monthly log and no larger map. These years are used up for this question.
- The gap has the right sign and about a third of the published size. That fits a weak real effect, and it fits luck. The study cannot tell them apart.
- If a weak effect is real, it does not wait to be used. After 63 sessions the gap is no larger than after 21, so there is no slow drift that would pay for the trades.
- One look afterwards, so it proves nothing: companies that simply sell more abroad, whatever happened there, did better by 0.37%. That is as much as the sign itself shows. The news may have added nothing.
- Large and small stocks look better and middle ones worse. Nothing about the idea explains that, and picking the better groups now would be choosing after the race.
- The test saw more than the [checker's formula](../ideas.md#how-it-knows-what-a-test-can-see) expected: clearly from about 0.48% instead of 0.63%.
