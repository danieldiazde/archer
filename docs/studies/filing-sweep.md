# Does the kind of an SEC filing alone say how the stock does next?

Registered December 28, 2026, before collecting any data. An independent review on the same day changed the plan, also before any data: 27 signs instead of 29, 120 quiet days instead of 91, a reason to buy is at most a lead, and cases that a known sign explains do not count. A second correction on December 29, before any result existed: the search ends with the last price of 2014. Until then its last cases could have been held into 2015, and so into the years that confirm.

## Question

Companies must tell the SEC about many events within days: a new auditor, a write-down, a warning from the stock exchange, new shares for sale. Does a stock do better or worse than similar ones in the month after such a filing, only because of its kind?

Investors read earnings releases within seconds, but few read a form about a changed auditor. If the price takes weeks to show such a fact, Archer could know something that the price does not show yet. Most of these facts are public and old, so the likely answer is no. A clear no is useful too. Then only reading the text can help, and no more tests of single kinds are needed.

## What is known

| Source | Finding |
| --- | --- |
| [Lerman and Livnat, 2010](https://www.doi.org/10.1007/S11142-009-9114-7) | Event reports under the rules of 2004. Some items were followed by a drift of up to 90 days in the expected direction |
| [Goldstein and Wu, 2016](https://www.aeaweb.org/conference/2016/retrieve.php?pdfid=21415&tk=BesFNks5) | 395,711 event reports from 1994 to 2012. The later a report comes, the smaller the move in the first four days. Later weeks were not measured |
| [Ben-Rephael and others](https://academicweb.nd.edu/~zda/8k.pdf) | 2010 to 2018. Most of the price move is over before the report is filed, and what follows in the next 30 days is small over all reports together |
| [Chen, Lopez-Lira and Zimmermann](https://arxiv.org/abs/2212.10317) | Searching 29,000 accounting ratios for a clear effect found patterns that later kept about half of their strength, as published ones did. So a broad search can work |
| [The same field, 136,000 strategies](https://arxiv.org/abs/2311.10685) | But what it found was mostly in small stocks and before 2004 |

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Those on the SEC's list today that filed a yearly or quarterly report since 2003. Funds are left out |
| Signal | The 27 signs below. A filing counts if the company filed none of the same sign in the 120 days before. It does not count on the day of an earnings report or in the 91 days after a late notice, because those signs are known |
| Return | From the first open after the filing became public to the close 21 sessions later |
| Comparison | Similar stocks from the common test |
| Test | The [form](../test-forms.md) `filing-sweep`: search in 2004 to 2014, confirm in 2015 to 2026. The older years choose between `buy` and `avoid`. An edge below 0.25% is not worth having |
| Period | A case of the older years counts only if its 21 sessions end by December 31, 2014. The item numbers of event reports exist since August 23, 2004, so those signs start 120 days later. Nobody at Archer has looked at returns by these signs |
| Costs | `buy` pays 0.10%, 0.25% or 0.60% by trading group. `avoid` costs nothing |
| Prices | Yahoo, from December 2002, frozen once |

**It passes** if at least one sign to `avoid` passes the older years and then the recent ones, where the limit for luck is divided by the number of signs opened. A sign to `buy` that does the same is a lead. **It fails** if no sign passes the older years. If signs pass the older years and none of them repeats, it is inconclusive. If every sign has too few cases, it says so.

| Sign | Kinds of filings | What happened |
| --- | --- | --- |
| `agreement` | `8-K 1.01` | A new important contract |
| `agreement-ended` | `8-K 1.02` | An important contract ended |
| `deal-closed` | `8-K 2.01` | A business was bought or sold |
| `new-debt` | `8-K 2.03` | New debt |
| `debt-due` | `8-K 2.04` | Debt has to be paid back early |
| `job-cuts` | `8-K 2.05` | Costs for closing or shrinking a business |
| `write-down` | `8-K 2.06` | Something is worth much less than the books say |
| `delisting-notice` | `8-K 3.01` | A warning from the stock exchange |
| `private-shares` | `8-K 3.02` | Shares sold privately |
| `holder-rights` | `8-K 3.03` | Changed rights of shareholders |
| `new-auditor` | `8-K 4.01` | Another auditor |
| `wrong-reports` | `8-K 4.02` | Old reports can no longer be relied on |
| `new-owner` | `8-K 5.01` | Another owner in control |
| `bylaws` | `8-K 5.03` | Changed rules of the company |
| `ethics` | `8-K 5.05` | Changed rules of conduct, or an exception from them |
| `investor-talk` | `8-K 7.01` | Something told to investors |
| `other-news` | `8-K 8.01` | Any other event |
| `corrected-year` | `10-K/A` | A yearly report is corrected or completed |
| `corrected-quarter` | `10-Q/A` | A quarterly report is corrected or completed |
| `shelf` | `S-3`, `S-3ASR` | Permission to sell new shares or bonds later |
| `offering` | `424B5` | New shares or bonds for sale |
| `small-offering` | `S-1` | The longer form, used by companies that may not use the short one |
| `staff-shares` | `S-8` | Shares for employees |
| `paid-in-shares` | `S-4` | Shares to pay for another company |
| `activist` | `SC 13D`, `SCHEDULE 13D` | A holder of 5% who may want influence |
| `large-holder` | `SC 13G`, `SCHEDULE 13G` | A holder of 5% who does not |
| `vote-fight` | `DEFC14A`, `PREC14A` | A fight about the votes of shareholders |

Left out: earnings (`2.02`), late notices and buyback offers, because earlier studies looked at them. Changes of directors and managers (`5.02`), because [another plan](ceo-departures.md) waits for those data. Cyberattacks (`1.05`), because the item is newer than the older years. Bankruptcies and votes about mergers, because most of these companies are gone, and those that are left had an unusual ending. Exhibits, other votes and code numbers without news.

Secondary: the results of each part by trading group. They decide nothing.

## What each result means

| Result | What follows |
| --- | --- |
| Pass | The sign gets a nightly paper log of new cases, and so does a lead. Using it in the paper portfolio needs its own plan and the owner's decision |
| Inconclusive | Nothing is built. The recent years of the opened signs are used up |
| Fail | The kind of a filing alone is dropped as a source of signals for one month. Archer then reads what filings say, instead of counting them |

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | The same list of companies, by the same rule. A stock with a filing is compared with all others that trade similar amounts on that day |
| Does the choice know the future? | Yes, in one way. The companies are those that still exist. That holds for both sides and both periods. But a company that survived a bad sign did better than one that did not. Risky signs look too good, so only `avoid` can pass. Signs of safe or often bought companies can look too bad |
| How else do the sides differ? | Companies with such filings are often smaller, riskier or have just fallen. The comparison takes out size, industry, past returns, price swings and traded dollars. It cannot take out everything |

## What it can detect

The chance that a real sign passes both parts, worked out with the formula of the [idea checker](../ideas.md#how-it-knows-what-a-test-can-see), if two signs are opened:

| Effect in a month | 1,000 cases in each part | 3,000 cases | 10,000 cases |
| --- | --- | --- | --- |
| None | under 1% | under 1% | under 1% |
| 0.5% | 1% | 3% | 6% |
| 1.0% | 8% | 29% | 57% |
| 1.5% | 34% | 79% | 96% |
| 2.0% | 70% | 98% | over 99% |

So it finds large effects of frequent filings. It misses an effect of half a percent, which would still be worth having.

## Known limits

- Companies that are gone are missing. A sign of risky companies looks better than it is. A sign of safe companies (`large-holder`, `staff-shares`, `shelf`, `investor-talk`) or of companies that are often bought (`activist`, `new-owner`, `vote-fight`) can look worse than it is. A pass of one of these seven needs new cases, like a lead.
- One report can hold several items. A sign may get the credit for another one in the same report. The result names what else came on the same days.
- A filing counts from its filing date, or from the day it came in if that is later. Many events were in a press release days before. The test asks only what is left for someone who reads the filing.
- Free prices have errors. The [rule for broken prices](crowd-jumps-revision.md) removes the worst ones.

## Run it

Merging the form `filing-sweep` into the private runner starts it. It runs once, after the engine has [found an old result again](../test-forms.md#the-engine-has-to-find-an-old-result-again).

## Result

**Inconclusive.** Run once on December 29, 2026, with prices through December 18, 2026. Input fingerprint `73f36b1d88db`. Of the 27 signs, one passed the older years, and it did not repeat.

| Avoid companies that announce a write-down, 21 sessions | 2004 to 2014 | Since 2015 |
| --- | --- | --- |
| **Did worse than similar stocks by** | **1.59%** | **0.39%** |
| 95% range of that loss | 0.43% to 2.84% | −0.76% to 1.47% |
| Random other stocks did as badly in | 0.1% of the draws | 28% of the draws |
| Cases | 333 | 304 |

| The other 26 signs in the older years | Signs |
| --- | --- |
| Nothing found | 23, among them new contracts, new debt, private share sales and job cuts |
| Fewer than 100 cases | Reports that can no longer be relied on, a new owner, a fight about votes |

Their recent years were never opened. The engine first found the [old study of late reports](late-filings-fair.md#result) again: −3.56% since 2015 and −0.80% before, from the same notices.

**What to make of it.**

- By the [table above](#what-each-result-means), nothing is built on it. The recent years of write-downs are used up.
- Among 27 worthless signs, one passes the older years by luck about every second time. So this one was probably luck, or it stopped working.
- Many common signs have narrow ranges. In 7,304 cases of a new contract the loss was 0.08%, and the range ends at 0.30%. The kind of a filing alone says next to nothing about the next month. If filings hold something, it is in what they say.
