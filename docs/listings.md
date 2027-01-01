# New listings

A company that sells shares to the public for the first time gets a new listing, also called an IPO. This page says what the past shows, what Archer watches every night, and when a decision makes sense. It is public information, so it [handles known information better](roadmap.md#new-information-first). It is not a signal.

## What 45 years show

All figures compare 9,254 US listings from 1980 to 2024 with similar companies, through December 2025. They are averages from [Jay Ritter's tables](https://site.warrington.ufl.edu/ritter/files/IPOs-long-run-returns-on-IPOs.pdf), counted from the **first closing price**.

| Time after the listing | New listings | Similar size | Similar size and price level |
| --- | --- | --- | --- |
| First day, from the offer price | +18.9% | | |
| Months 1 to 6 | +4.9% | +5.5% | +4.3% |
| Months 7 to 12 | 0.0% | +5.5% | +4.0% |
| Year 2 | +5.8% | +13.7% | +12.6% |
| Year 3 | +11.8% | +15.6% | +12.6% |
| Year 4 | +20.5% | +16.3% | +16.8% |

- **The first day belongs to others.** The 18.9% go to those who get shares at the offer price. Whoever buys in the market pays the higher price.
- **Six quiet months, then a bad year and a half.** Early owners usually may not sell for about 180 days. Around the end of that lock-up [prices fell more than usual](https://aaltodoc.aalto.fi/items/05aae052-991d-4947-8363-6b2a5df9fb89/full) in 2,428 US listings from 2003 to 2022, most for companies backed by venture capital.
- **Size changes the picture.**

| Yearly sales before the listing | Listings | Three years against similar companies |
| --- | --- | --- |
| Under $10 million (2025 dollars) | 1,739 | −34.0% |
| $1 billion and more | 866 | +0.6% |

So for a giant the past gives no reason to stay away, and none to hurry. Against the whole market the giants were 2.1% behind in three years, and all listings 20.5%. The table by month covers all listings together, so it cannot say whether giants also had a weak second half year.

## When a decision makes sense

| Date | Why it matters |
| --- | --- |
| The first public filing | The accounts can be read for the first time. It has to be public at least 15 days before the company presents itself to investors |
| The first price | The value of the whole company is known |
| The first quarterly report | The first numbers without a sales pitch around them |
| The end of the lock-up | More shares can come to the market. Large listings often free some holders earlier, after their results |
| Month 24 | The weakest stretch of the average listing is behind it. In year 3 it was still slightly behind |
| One year, or up to a month more | The [stock score](stock-score.md) can rate the company. Its trend part needs a year of prices |

**Archer does not buy a stock before it has a score.** So no new listing enters the [paper portfolio](paper-portfolio.md) in its first year. A stricter rule, such as none before month 24, would be a change of the portfolio's limits. That is the owner's decision.

## The watch

Once a night, the [private runner](decisions/0014-forecast-host.md) reads the SEC's list of filings.

- **Every new listing** on a stock exchange is followed for two years: first price, money raised, lock-up, first report. Companies that reported before, blank check companies and funds are left out.
- **Names that the owner asks for** are watched from their first public filing. Each step opens one issue: filed, withdrawn, priced, first report, lock-up about to end. The watch compares names as filed. A company that files under another name needs its SEC number in the list.
- **Who does the same?** Each named company, and each one that raised at least $1 billion, is put on the [map of similar companies](studies/similar-companies.md#the-map-and-new-listings) by the words of its prospectus. The status page names the five listed companies most like it. This is no signal.
- **A number that cannot be read with certainty stays empty**, with a link to the prospectus.

The code is [`events/listings.py`](../src/archer/events/listings.py).

## Why there is no test

The [idea checker](ideas.md#the-checker) says stop to "avoid companies from month 7 to month 24". The published tables use every year through 2025, so almost no unseen years are left. Held for a quarter, half of the effect is about 0.9%, and in one year a test only sees 9% or more. A test of our own would add nothing to 9,254 listings.

## Limits

- The tables leave out banks, property trusts, foreign companies listed through certificates (ADRs) and offers under $5, offers of shares together with warrants (units) and small sales without a guarantee by the bank. The watch follows some of these.
- The watch misses direct listings without an offer price, and parts that a company splits off.
- A lock-up can end early by agreement. Watch the news, not only the date.
- Averages change. The 1,724 listings from 2011 to 2024 fell behind similar companies by 16.4% in three years, against 8.9% for all years.
