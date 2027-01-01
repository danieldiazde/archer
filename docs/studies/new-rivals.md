# Do stocks fall in the month after a company like them goes public?

Registered January 1, 2027, before collecting any prospectus or price for it, or computing any result.

## Question

SpaceX goes public. Many people who want it sell something else to pay for it, and what they sell is often the company most like it. Does Rocket Lab keep falling in the weeks after?

If it does, Archer should not buy such a company in that month. OpenAI may be the next large case.

What would Archer know here that the price does not show yet? Which companies are most like the newcomer. Everyone knows the one famous rival. The other twenty have to be found by comparing what all companies write about themselves. The reason for a slow price would be that someone has to sell, whatever the price.

## What is known

| Source | Finding |
| --- | --- |
| [Hsu, Reed and Rocholl](https://leeds-faculty.colorado.edu/bhagat/newgamein%20townipos.pdf) | The closest study: 134 listings from 1980 to 2001 in the US, each the largest of its industry in six years. Their listed competitors fell, and kept falling: 0.68% from ten days before to one day after, and 1.87% to day 20. So about **1.2% came after the listing**, when everyone knew of it. After withdrawn listings, competitors rose |
| [Braun and Larrain](https://econpapers.repec.org/article/ouprfinst/v_3a22_3ay_3a2009_3ai_3a4_3ap_3a1505-1544.htm) | 254 listings in 22 emerging markets: stocks that move like the newcomer fell in the month of the listing, more so for large ones. This speaks for selling to make room |
| Against it: [Spiegel and Tookes](https://www.stern.nyu.edu/sites/default/files/assets/documents/Yale%20-%20Spiegel%20Tookes-%20IPO%20rivals.pdf) | Listings in the US from 1983 to 2012: rivals lose value because the whole industry changes, and a listing only announces it. They test no trading |
| Against it: age | The only US numbers for the weeks after a listing end in 2001, and everybody can read them since 2010 |

**What the checker says.** The [idea checker](../ideas.md#the-checker) takes half of the 1.2%, 14 unseen years and about 1,600 cases a year. That is an estimate: some 70 proper listings in the nightly watch of 2026, with 24 rivals each. Its usual spread for events comes from wild stocks, such as those that jumped or reported late. With it, the answer is `stop`: a test would show the loss in 50% of cases, and 80% is asked for. Rivals of a newcomer are ordinary stocks. Their spread was measured in the [last study](foreign-sales.md#result): 11.2% a month instead of 18%. With that number the answer is `go`, with 88%. Both answers are given here because the second one came after the first.

## Plan

| Choice | Fixed value |
| --- | --- |
| Newcomers | Every company whose first final prospectus (form 424B1 or 424B4) was filed from January 1, 2013, and that had filed no annual or quarterly report before. Its prospectus names the New York Stock Exchange, the Nasdaq Global Select Market or the Nasdaq Global Market as the place of its listing. Funds and blank check companies are left out. Newcomers that later left the market stay in |
| What the newcomer does | The part "Business" of that prospectus, read as in the study of [similar companies](similar-companies.md#plan) |
| Its rivals | On the newest map of that study drawn before the prospectus was public: the 1% of the companies that are most like the newcomer, by the same measure. With 2,400 companies that is 24 |
| Cases | Each rival whose stock traded at least $2 million on a usual day. A stock counts once in 21 sessions, for the first newcomer |
| Return | From the first open after the prospectus was public to the close 21 sessions later |
| Comparison | Stocks of the same trading group with similar trading size, trend, last month and volatility, from the [common test](../bench.md). **The industry is not taken out.** The published loss is one of whole industries, so taking it out would remove what is asked for. With the industry taken out it is a side result |
| Test | The common test, kind `avoid`, 21 sessions |
| Period | January 2013 to the last listing whose 21 sessions are over. The studies above end in 2012 |
| Costs | None, because nothing is bought |
| Maps | Drawn again from the words that the study of similar companies keeps for every quarter |
| Prices | From January 3, 2011, frozen once for this study |
| Stops | Nothing is judged if more than 20% of the newcomers have no readable part "Business", if more than 2% of the prospectuses do not load, or if there are fewer than 500 newcomers |

**It passes** if all of these hold:

1. The whole 95% range of the loss is above zero.
2. Random other stocks of the same groups and days do as badly in at most 2.5% of the draws.
3. The loss is above zero for listings before 2020 and for those from 2020 on.
4. It is above zero without the listings of 2021 and 2022. Everyone remembers that wave of listings and the fall that followed, so these years are not really unseen.

**It fails** if the whole range is below 0.25%. Anything else is inconclusive.

Reported as well, without a vote: the loss with the industry taken out, over 5 and 63 sessions, for the ten most similar companies alone, and for newcomers that raised at least $1 billion, where the sum can be read.

## What each result means

| Result | What follows |
| --- | --- |
| Pass | The owner decides whether the paper portfolio stays away from the companies most like a newcomer for a month. Every new listing is written down with its rivals the night its prospectus is public, and the loss is compared a month later |
| Inconclusive | New listings and their rivals are written down the same way, on paper, because that costs nothing. Nothing is avoided |
| Fail | The idea is dropped. The status page still names who is most like a newcomer, as information |

A pass earns nothing by itself. It only keeps the portfolio out of some stocks.

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | Rivals and comparison stocks are on the same map and trade in the same sessions. Only the likeness to the newcomer decides |
| Does the choice know the future? | The map is older than the prospectus. The list of companies with prices is today's, so rivals that left the market are missing. Newcomers need no price, so none is missing for that reason |
| How else do the sides differ? | Companies choose to list when their industry is popular. Popular industries often cool down afterwards, also without any newcomer. This test cannot tell the two apart, and for staying away it does not have to. The side result without the industry shows how much is left |

## What it can detect

From 200 invented markets per line, with a fast stand-in for the common test: 164 months, about six newcomers a month that come in waves and crowd into a few of 60 industries, 2,400 stocks with a spread of 9%, 12% and 15% a month, and industries that move 3.5% a month on their own. Of 24 rivals, 20 are really alike. A hidden taste means that the market also likes or dislikes all rivals of a month by a random amount of that size. Nobody knows how large it is, so three sizes are shown: none, 1% and 2%. The fourth condition is not part of the stand-in, so the real test passes a little less often.

| True loss in 21 sessions | It passes | It fails |
| --- | --- | --- |
| None | 2%, 4%, 4% | 44%, 25%, 17% |
| 0.3% | 51%, 40%, 28% | 1%, 1%, 2% |
| 0.6% | 98%, 96%, 68% | 0%, 0%, 0% |
| 0.9% | 100%, 100%, 96% | 0%, 0%, 0% |
| 1.2% | 100%, 100%, 100% | 0%, 0%, 0% |

The published loss is the last line, and half of it the third one.

## Known limits

- The published study took the largest listing of an industry in six years. This one takes every proper listing, because there are too few giants. An average newcomer may not move anyone.
- Much of the fall in the published study came before the listing. Archer acts after the prospectus is public and misses that part.
- **Companies that left the market are missing** among the rivals. Free price sources drop them, and some of them fell most.
- Banks and some others write prospectuses without a part that is called "Business". They are left out and counted.
- Direct listings without a prospectus of this kind are missing.
- The map is only as good as the words. If the study of [similar companies](similar-companies.md) shows that it is poor, this test suffers too.
- Waves of listings are hard to invent well. The real swings may be larger than the largest ones in the table.

## Run it

Not built yet. It will use the words that the study of similar companies keeps, so no annual report is read again. It will read about 1,500 prospectuses. The [private runner](../decisions/0019-waiting-jobs.md) will do it once.

## Result

Not run yet.
