# Can a small holder earn from buyback offers?

Registered December 24, 2026, before collecting any past offer or price.

## Question

A company sometimes offers to buy back its own shares at a price above the market. This is an **issuer tender offer**, and the company tells the SEC with a form called SC TO-I. If holders offer more shares than the company wants, everyone gets only a part. Many offers make one exception: holders of fewer than 100 shares who offer all of them are bought in full, before anyone else. This is the **odd-lot** rule.

A large fund cannot use this rule, so the gap between the market price and the offer can stay open. One independent count found 57 usable offers since 2001, with $89 of profit each on average, and much less under cautious assumptions.

Was the gap real in past offers, after all costs?

This adds little new information to Archer. The offer is public. What differs is that a small holder can act on it and a large one cannot.

## Plan

| Choice | Fixed value |
| --- | --- |
| Offers | Every SC TO-I since January 2, 2015 by a company that is listed on a US stock exchange today, with complete terms and no record date |
| Complete terms | The lowest price, the highest price and the expiry date can each be read with certainty |
| Buy | 99 shares at the open of the second session after the filing date, if the lowest offer price is at least 1% above that open |
| Time to take part | The offer, as known before the purchase, expires at least 3 sessions after the day of purchase |
| End | The final price from the last amendment. Without a readable end: sold at the open ten sessions after the expiry |
| Withdrawn offer | Sold at the open of the session after the filing that says so |
| Changed offer | Left out if its price range changes before the purchase. If the range is raised later, the final price may reach the new top |
| Costs | $1 per purchase or sale and $25 per offer |
| Main number | Average profit per offer in dollars |
| Range | 95%, resampling offers, 5,000 draws |

A **record date** means that only holders who already owned the shares on a past day get the rule. A new buyer gets nothing from it, so these offers are left out.

The $25 is a handling fee. Many brokers charge it for taking part in an offer. Results are also shown without it.

**It passes** if there are at least 15 offers, the low end of the range is above $0 and at least 75% of offers made a profit. **It fails** if there are at least 15 offers and the high end of the range is below $10. If both hold, it fails: a sure but tiny profit is not worth the work. Anything else is inconclusive.

## What each result means

| Result | Meaning |
| --- | --- |
| Pass | Past offers paid a small holder. This earns only a longer paper record. |
| Fail | The gap is too small to matter after costs. Stop collecting offers unless the costs change. |
| Inconclusive | Too few offers, or too mixed. Keep the nightly paper record and look again later. |

A pass cannot be large. There are about two or three usable offers a year, and each holds 99 shares. That is a few hundred dollars a year at best.

## How the text is read

A fixed set of patterns reads each offer and amendment. It does not guess. Two different prices or dates for the same thing count as unreadable. The collected files keep the sentence behind each value, so that a person can check every offer by hand. Check them **before** reading the result, and record any correction with its reason.

An offer's price is in the shares of its filing day. Yahoo restates old prices after a stock split, so the study undoes every split dated after the filing. An offer with a split between its filing and its end is left out and counted.

## Known limits

- **Missing companies.** Only companies listed today have free prices. Companies that were bought or went bankrupt are missing. Their offers may have ended worse or better.
- **Unread offers.** Offers that the patterns cannot read are left out. They may differ from the others.
- **Ends.** Where the final price cannot be read, the study sells at the market price. This is cautious.
- **Changed offers.** A company can raise a single fixed price while the offer is open. The patterns do not notice that. The higher final price then counts as unreadable, and the study sells at the market.
- **Moved dates.** An extension of more than 120 days counts as a misreading, because loans and other contracts have dates too.
- **Canadian companies** often use another form (SC 13E4F). The study and the nightly search do not see their offers. Docebo's offer of February 2026 is an example.
- **Taxes, dividends and currency** are left out. For a holder outside the US, tax can be much larger than the usual gain. The [offer by Gran Tierra](https://www.sec.gov/Archives/edgar/data/0001273441/000119312526503422/d210275dex99a1a.htm) of December 2026, for example, withholds 30% of such a payment unless documents show a lower rate. Added on December 26, 2026, after the result.
- **A broker** may not take part in time, or may close its deadline days before the offer's.
- **A very recent split** that Yahoo has applied to prices but that falls after the last saved day is not visible in the files.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/small-offers offers-collect
uv run --frozen python -m archer.events runs/small-offers offers-prices
uv run --frozen python -m archer.events runs/small-offers offers-measure
```

`filings.jsonl` holds the offers with an odd-lot rule and the ends read from their amendments. `left.jsonl` holds the rest, with the reason. `result.json` lists every offer with all its numbers.

## The nightly paper record

```sh
uv run --frozen python -m archer.forecasts runs/offers offers
```

Run it once a night after the close. It reads new filings, writes each purchase down before the market opens, and follows each one to its end. The rules are those above, with two differences. It buys at the open of the next session after it first sees the offer, and it also asks for the 1% gap at the last close. It places no order.

## Result

**Inconclusive.** Run once on December 25, 2026, with prices through December 17, 2026. Input fingerprint `683afcf2f1a3`.

Of 107 offers with complete terms since 2015, only 17 were at least 1% above the market on the day of purchase. For 82 the gap was already closed, 7 had no price on that day, and one was not finished.

| Offers | Number | Average profit | 95% range | With a profit |
| --- | --- | --- | --- | --- |
| **All, after costs** | 17 | **$17** | **−$64 to +$88** | 65% |
| All, without the $25 fee | 17 | $42 | −$39 to +$113 | 82% |
| Final price readable | 13 | $54 | $16 to $104 | 77% |
| Final price not readable, sold at the market | 4 | −$104 | −$377 to +$168 | 25% |

**What it means.** All 17 offers together made $291 in twelve years, with 99 shares each. Even the top of the range would be about $125 a year. The rule is real, and the money is too small to matter. The nightly paper record goes on, because it costs nothing. No more work goes into this idea unless many more offers appear.

The plan asked for a check of every offer by hand before reading the result. That did not happen. A single misread price could move the average, but not the conclusion.
