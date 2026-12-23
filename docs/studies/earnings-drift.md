# Do stocks that jump on earnings keep rising for a month?

Registered December 22, 2026, before collecting any filing or price. **Revision 2**, the same evening, before any result was seen. This is Archer's main study.

## Question

When a company surprises the market, the price jumps. Does it keep moving in the same direction for the next month by enough to pay for the trade?

This is one of the oldest known effects, and it has faded. [One study](https://cfr.ivo-welch.org/forthcoming/papers/martineau2021rest.pdf) finds it gone in large stocks since about 2006. [A 2026 test](https://github.com/guptagaurav-info/earnings-drift-out-of-sample) still finds some, and less in the latest period. Archer uses it because announcements are frequent, free to date and full of text for an AI to read later. The simple rule here is the bar that AI must beat.

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | Every third entry of the SEC's ticker list, until 1,000 active domestic filers |
| Events | Form 8-K with item 2.02 since January 2, 2015. A filing within 30 days of the last one is ignored |
| Surprise | The stock's return minus SPY over the two sessions around the filing, divided by its usual two-session move over the 63 sessions before |
| Buy signal | A surprise in the top fifth of the previous 252 sessions, compared only with stocks that trade similar amounts. At least 100 earlier announcements are needed |
| Return | From the next open to the close 21 sessions later, minus SPY |
| Comparison | The average return of every announcer in the same trading group and quarter |
| Range | 95%, resampling whole quarters |

Costs are assumptions for buying and selling once. Traded dollars are the median of the 63 sessions before the announcement.

| Group | Traded per day | Cost |
| --- | --- | --- |
| Large | At least $50 million | 10 basis points |
| Middle | $10–50 million | 25 |
| Small | $2–10 million | 60 |
| Left out | Less than $2 million | |

**It passes** if the whole range after costs is above zero and the average is positive before and after January 1, 2021. **It fails** if the whole range is below 25 basis points, which is about 3% a year when the money is always invested. Anything else is inconclusive. Results at 5 and 63 sessions, and for each trading group, are secondary. They cannot rescue the main one.

A pass is a reason to log forecasts on new announcements. It is not a reason to use real money.

**What it can detect.** These figures assume a typical spread of 12% per trade and quarters that move the average by 1%. They are guesses to be checked against the result.

| Trades | Average gain after costs needed for an 80% chance of passing | Chance of "fails" if there is no effect |
| --- | --- | --- |
| 2,000 | 86 basis points | 43% |
| 4,000 | 68 | 62% |
| 6,000 | 61 | 72% |

## Known limits

- The list holds companies that exist today. Failed and acquired companies are missing, so the plain returns of this group look better than they were. The study compares announcers with each other, which removes most of that, not all. Never quote its returns as what an investor would have earned.
- The spread of each stock is not measured. The three cost levels are rough.
- The two-session window catches a release shortly before its filing. It misses releases filed more than a day late.
- Announcements with missing prices are dropped and counted, including those where prices stop after the purchase.
- The price reaction is a crude measure of surprise. Analyst estimates would be better and are not free.

## Revision 2

Two faults were found while the first run was still collecting filings. Neither changes the question, the rule or the pass mark. If the first run still produces a result, revision 2 replaces it, whatever either one says.

- **Clock.** The feed's times are UTC. The first version read them as New York time, to be safe, so a release published before the open was traded a session later than necessary. A real filing showed a gap of exactly five hours. Before measuring, the scheduled run compares filings from different years with the time printed inside them, and stops if any differ.
- **Last prices.** The newest closing prices can be blank for hours. The sample now ends five sessions before the download.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.events runs/earnings-drift earnings-collect
uv run --frozen python -m archer.events runs/earnings-drift earnings-prices
uv run --frozen python -m archer.events runs/earnings-drift earnings-measure
```

The first two steps can be resumed. They freeze their inputs, and the report records a fingerprint of them.

## AI comparison, later

An AI will read the same releases and rank them. It is judged only on announcements that arrive after its answer is locked in the [forecast log](../forecast-log.md), because a model may remember what happened. It earns its place if it beats this rule on the same announcements after its own cost.

## Result

**Fail.** Run once on December 22, 2026, with prices through December 15, 2026. Input fingerprint `9d12a61d0309`.

| 21 sessions, compared with other announcers | Average | 95% range | Trades |
| --- | --- | --- | --- |
| Before costs | −0.04% | −0.39% to +0.31% | 5,732 |
| **After costs** | **−0.32%** | **−0.67% to +0.02%** | 5,732 |
| After costs, before 2021 | −0.53% | −1.02% to −0.05% | 2,253 |
| After costs, from 2021 | −0.19% | −0.65% to +0.28% | 3,479 |

Buying after a strong price reaction earned nothing before costs. The loss after costs is roughly the cost itself. The results at 5 and 63 sessions agree.

By group after costs, large stocks gained 0.13% (−0.25% to +0.53%), middle ones lost 0.41% and small ones lost 0.87%. The gain in large stocks is well within luck, and choosing it now would be picking a winner after the race.

**What it means.** This rule is dropped as a reason to buy. It says nothing about a better measure of surprise, such as analyst estimates or the text of the release. In the [forecast log](../forecast-log.md) the rule stays as a reference, but beating it is no longer enough: an AI must also earn something after costs.

**Checks.** The feed's clock matched 20 filings from 2015 to 2026. Of 36,577 filings, 28,651 could be used. Most of the others were in stocks that trade too little. The spread per trade was 10%, close to the assumed 12%. Companies that failed or were bought are missing.
