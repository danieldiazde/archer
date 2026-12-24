# Do jumps without company news also fade in other companies?

Registered December 23, 2026, after the [first study](crowd-jumps.md) passed and before collecting any filing or price of these companies.

## Why

The first study passed on 1,000 companies. One pass can be luck, and live results will take years to settle it. Two thirds of the SEC's list were never looked at. Testing the same rule on them, unchanged, is the fastest honest check.

## Plan

Everything is the same as in the first study: the jump, the missing filing, the comparison, 21 sessions, the range and the rule for passing. Only the companies differ.

| Choice | Fixed value |
| --- | --- |
| Left out | Every company that the first study looked at, used or not |
| Companies | Every second one of the rest, in the order of the SEC's list, until 1,000 active domestic filers |

The remaining companies stay untouched for a later idea.

| Result | What happens |
| --- | --- |
| Pass | The effect is treated as real enough to use. Plan a paper test of betting against such jumps, with borrowing costs and a limit on losses |
| Inconclusive | Keep logging the nightly warning. Do not build on it |
| Fail | Drop the signal and record the first pass as probable luck |

**What to expect.** First results are usually too good. If the true average is −1.48% as in the first study, this test passes about 85% of the time. If it is −1.0%, a little over half the time.

## Known limits

- It covers the same years. A cause that hit all stocks at once, such as the wave of small investors in 2021, would show up in both studies.
- Failed companies are missing here too.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/crowd-jumps-2 crowd-collect --earlier runs/crowd-jumps/companies.jsonl
uv run --frozen python -m archer.events runs/crowd-jumps-2 crowd-prices
uv run --frozen python -m archer.events runs/crowd-jumps-2 crowd-measure
```

## Result

**Inconclusive, with a data fault.** Run once on December 23, 2026, with prices through December 15, 2026. Input fingerprint `b7e1a1e0382f`.

| 21 sessions, compared with similar stocks | Average | Median | 95% range | Events |
| --- | --- | --- | --- | --- |
| **Jump without a filing** | **+12.10%** | −1.75% | −0.86% to +37.15% | 1,726 |
| Before 2021 | +26.92% | −1.18% | −1.04% to +77.23% | 776 |
| From 2021 | −0.00% | −2.15% | −1.64% to +1.76% | 950 |
| Jump with a filing | −0.47% | −0.52% | −2.21% to +0.66% | 3,107 |

**The averages cannot be trusted.** Before 2021 the spread is 8,099% per event. In the first study it was 17%. A single price series is almost certainly broken, probably by a reverse split that the provider missed. The study had no check for that. That gap is a mistake in the design of both studies.

**It is still no confirmation.** The years from 2021 do not show such a spread, and their average is zero. In the first study it was −1.92%. The typical stock fell in both studies, but a few large gains made up for it here. The first study shows no sign of the same fault: its spread is ordinary, and its average and median agree.

## What follows

1. List every sudden price change in both studies' frozen prices, without showing which ones belong to events.
2. Fix one rule for broken prices from that list, before computing any new average.
3. Register that rule as a revision, and apply it to both studies. The results above stay as they are.

The rule and the plan are in the [revision](crowd-jumps-revision.md). The fault was not a missed split. A company left bankruptcy with new shares, and the provider joined them to the cancelled ones.

Until then the nightly warning keeps logging, and nothing is built on it.
