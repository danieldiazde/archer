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

Not run yet.
