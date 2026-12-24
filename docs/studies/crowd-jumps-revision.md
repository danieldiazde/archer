# Both crowd studies again, without broken prices

Registered December 23, 2026, before computing any new average. It revises the [first study](crowd-jumps.md) and its [repeat](crowd-jumps-repeat.md), whose results stay as they are.

## Why

One broken price decided the average of the repeat. The list of sudden price changes in both studies' frozen prices showed what such cases look like. The list names no events, so it cannot show which rule would help the signal.

Among stocks that trade enough to count, nine prices at least tripled from one session to the next:

| Stock | Session | Price | Shares traded | What happened |
| --- | --- | --- | --- | --- |
| CHRD | Nov 20, 2020 | × 258 | × 0.6 | Oasis Petroleum left bankruptcy. [The old shares were cancelled](https://www.sec.gov/Archives/edgar/data/1486159/000148615921000017/oas-20201231.htm) and new ones began to trade. The provider joined the two |
| IGR | Jan 2, 2026 | × 3.0 | × 0.2 | A [reverse split in September 2026](https://www.sec.gov/Archives/edgar/data/0001268884/000119312526385219/d157984dex992.htm) was applied only back to this day. The fund itself reported [$4.57 on January 7](https://www.businesswire.com/news/home/20260109854780/en/), while the provider shows about $13 |
| INO, IRLA, MDGL, MFA, OCGN, QURE, SMMT | 2020 to 2026 | × 3.0 to 4.1 | × 2 to 70 | Ordinary large moves with a rush of trading. Not checked one by one |

IGR belongs to the first study. So its prices had a fault too, although its spread looked ordinary.

## The rule

A price series is **broken** at a session if its adjusted close is at least three times the last good one while no more shares were traded than on that day. A return across such a session is unknown, for the stock and for every comparison that would use it. The stock can have no event until 65 clean sessions have passed.

News that triples a price brings a rush of trading. A missed split or new shares do not. In the list, the rule marks the two confirmed faults and none of the other seven.

## Plan

Everything else stays the same: the frozen filings and prices, the events, the comparison, 21 sessions, the range and the rule for passing. The run first checks that the inputs still have their recorded fingerprints, `7b126efc3ce5` and `b7e1a1e0382f`.

| Result | What happens |
| --- | --- |
| Both pass | Treat the effect as real enough to plan a paper test |
| Only the first passes | The signal stays unproven. Keep the nightly warning as a record and build nothing on it |
| The first no longer passes | Drop the signal. Record the first pass as a product of bad data or luck |

**What was already known.** The repeat averaged −0.00% from 2021 on, a period without the large fault. So the second line is the most likely outcome. Removing a huge gain can only lower the repeat's average. Passing would still need a clear effect in both periods.

## Known limits

- Smaller faults remain possible, such as a missed 1-for-2 reverse split.
- A missed forward split looks like a sharp fall on heavy trading, like bad news. The rule cannot tell them apart. The list shows no obvious case, and in every fall at least three times as many shares were traded.
- A shareholder who held through a bankruptcy lost almost everything. Here that loss is unknown instead of counted.

## Result

**Only the first study passes.** Run once on December 23, 2026, on the same frozen inputs, with prices through December 15, 2026.

| 21 sessions, compared with similar stocks | First study | Repeat |
| --- | --- | --- |
| **Jump without a filing** | **−1.48%** (−2.43 to −0.58), 1,616 events | **−0.09%** (−1.11 to +1.06), 1,725 events |
| Before 2021 | −0.98% (−2.06 to +0.02) | −0.19% (−1.31 to +1.09) |
| From 2021 | −1.91% (−3.41 to −0.51) | −0.00% (−1.64 to +1.76) |
| Median | −1.64% | −1.67% |
| Jump with a filing | +0.14% | +0.20% |

IGR changed the first study by less than 0.01 points. CHRD had moved the repeat by 12.

**What it means.** The signal stays unproven, as the plan set out for this case. The repeat used other companies and the same rule, and found nothing on average. The typical stock did fall in both. In the repeat, a few large gains made up for it. A holder or a short seller gets the average, and not the median. Taken together, all 3,341 events average about −0.76%. That is a description after the fact and not a test.

The nightly warning goes on as a record. Nothing is built on it. A new test would need a new reason, and not another try at the same rule.
