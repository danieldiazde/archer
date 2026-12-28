# Do three more option prices show how large the next market moves get?

Registered December 27, 2026, before collecting any data, or computing any result.

## Question

Archer already forecasts how large the moves of SPY will be. It uses recent moves and the VIX, which is the price of insurance for the next month. Three more prices describe that insurance. Do they make the forecast better?

| Sign | What it says |
| --- | --- |
| VIX divided by VIX3M | Whether people pay more for the next month than for the next three. Above one means stress now |
| VVIX | How uncertain the VIX itself is |
| SKEW | How much more people pay for insurance against a very large fall than against a normal one |

What would Archer know here that the price does not show yet? Nothing about direction. These are public prices, so this handles known information better. Its use is risk: how much could be lost, and when a paper portfolio should expect rough days.

## What is known

| Source | Finding |
| --- | --- |
| [Clements, Liao and Tang, 2022](https://econpapers.repec.org/RePEc:wly:jforec:v:41:y:2022:i:1:p:86-99) | The slope of insurance prices over time improves forecasts at several horizons, also against a model that already has the VIX |
| [OptionMetrics, May 2026](https://optionmetrics.com/research/dealer-gamma-exposure-and-overnight-gap-risk-incremental-information-in-low-volatility-regimes/) | VIX3M divided by VIX and SKEW carry only weak signs of overnight jumps, and only in calm markets |
| [A test committed in advance, 2026](https://tim.bai.uno/does-high-gex-mean-a-quiet-tomorrow-i-tested-it-once/) | The positions of option dealers, widely blamed for November 5, 2026, hardly add to an option-based forecast of the next day: the explained share rises from 0.340 to 0.342 |
| [Prices of November 4, 2026](https://www.home.saxo/en-mena/content/articles/options/vote-premium-drains-from-the-front---options-brief---5-november-2026-05112026) | The evening before the crash the VIX had dropped to 16.61 and longer insurance cost more than short, which is the calm pattern. Only SKEW stood high, near 150 |
| [Decision 0013](../decisions/0013-risk-baseline.md) | On the S&P 500 from 2004 to 2018, adding the VIX to the best model without it cut the error by about 7% to 12% |

The line about November 4 speaks against the idea. It was known when this plan was written.

## Plan

| Choice | Fixed value |
| --- | --- |
| Market | SPY |
| Forecast | Mean daily variance of the next sessions, as in the [forecast log](../forecast-log.md#what-it-asks) |
| Old model | `log_har_vix`, the baseline of the nightly log |
| New model | The same, plus the logarithms of all three signs. No other form is tried |
| Main horizon | 5 sessions |
| Learning | Every day anew, from all earlier days whose outcome is complete by that close. The first forecast comes after 756 usable days |
| Period | Prices from January 3, 2006 to December 24, 2026. The youngest index decides when learning begins. The signs should exist from about 2007, so forecasts should start around 2010 |
| Error | QLIKE, as in the log. The gain is how much lower the average error of the new model is |
| Test | Diebold–Mariano, two-sided, on days that both models answered |
| Missing days | A day without one of the four index values is left out for both models. More than 5% such days, one value repeated for more than 10 sessions, or fewer than 2,500 days with a forecast stop the study without a result |
| Costs | None. Nothing is traded |
| Prices | Yahoo, saved once |

**It passes** if the error is at least 2% lower, p is below 0.05, and the error is lower in both halves of the days. **It fails** if the error is not lower. Anything else is inconclusive.

Reported as well, without a vote: the gain at 1 and 21 sessions, and the gain on calm days, when the VIX is below its median so far.

**The gauge.** The same run measures how falls relate to the forecast of the old model, and saves it for the [gauge](../gauge.md) on the status page. The gauge exists whatever the verdict is. The run also reports how often the gauge was right about falls of 2% in one session, 4% within 5 and 8% within 21, each day using only what was known then. It speaks once 252 such falls are complete, so from about the beginning of 2011. And it lists the twenty worst days from then on, with what the gauge said the evening before, whether it saw them or not.

**December 27, 2026, after registration and before collecting data.** The gauge alone, without the three signs, was tried on S&P 500 prices from 1999 to 2018. Of the twenty worst days, 19 followed an evening it called rough, against 14% of all evenings. Nearly all of them lay inside a crisis that had already begun. Its words then changed: they now compare an evening with the evenings before it, because the first version called 72% of evenings calmer than usual. The question, the rule, the horizons and the size of the falls did not change.

**Later the same day, after an independent review and still before collecting data.** The gauge first waited for 504 falls, which would have left out August 2011. It now waits for 252. A value that stands still stops the study, and rows on holidays are ignored. The rule did not change.

## What each result means

| Result | What follows |
| --- | --- |
| Pass | The new model joins the nightly log as a challenger. It replaces the old one only after it also wins there, by the rule in [decision 0013](../decisions/0013-risk-baseline.md) |
| Inconclusive | The gauge keeps the old model. The three signs are not collected |
| Fail | The same, and the idea is dropped |

No result changes the size of any position. That would need a decision of the owner.

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | The same days, prices and method. The only difference is the three signs |
| Does the choice know the future? | The signs were chosen from published work that covers part of the period. Each forecast uses only earlier days |
| How else do the sides differ? | The new model has three more numbers to learn, which costs it a little accuracy. The test below includes that |

## What it can detect

The method was tried on S&P 500 prices and the VIX from 2002 to 2018 with three invented signs, which move as slowly as real ones and are partly tied to the VIX. It learned anew every 21 sessions and gave 3,523 days with a forecast. The real test should have about 4,200.

| Typical gain | It passes | It fails |
| --- | ---: | ---: |
| None: the signs mean nothing (400 tries) | under 1% | 85% |
| 1.4% lower error (120 tries each) | 22% | 16% |
| 3.6% | 65% | 2% |
| 6.6% | 92% | 0% |
| 10.7% | 100% | 0% |

None of the 400 tries without an effect passed. The review repeated this with other invented signs, and up to 2% passed.

## Known limits

- One market and one path of history. The large moves come from a few episodes, such as 2011, 2020 and 2025.
- Yahoo's copies of the indexes can hold gaps or repeated values. Gaps are counted, and short repeats cannot be seen.
- Errors on neighbouring days resemble each other for longer than the test assumes. That makes p somewhat too small. The size of the gain and both halves count as well.
- The VIX closes 15 minutes after the stocks. The forecast is meant for the next session, so this does no harm there.
- The nightly log learns from 2015 on, this study from 2007 on. The result says how far apart the two are, for each horizon and also on rough evenings. On older prices such a difference changed the word for the next week on 2% to 8% of evenings.
- Sudden news cannot be seen in any of these prices. The gauge describes how rough the market is, not what will happen to it.
- The positions of option dealers are missing. The free history that others use comes from a provider whose [terms](https://squeezemetrics.com/monitor/terms) do not let a script collect data without written permission.

## Run it

```sh
uv run --frozen python -c "
from pathlib import Path
from archer.forecasts import gauge
root = Path('runs/market-signs')
gauge.save_prices(root)
print(gauge.measure(root)['verdict'])"
```

The private runner does this once, after the merge.

## Result

**Pass.** Run once on December 28, 2026, with prices through December 24, 2026. The three signs made the forecast for the next 5 sessions better.

| Horizon | Days with a forecast | Error of the new model | p | First half | Second half |
| --- | ---: | ---: | ---: | ---: | ---: |
| **5 sessions, which decides** | 4,190 | **4.4% lower** | 0.019 | 1.8% lower | 6.8% lower |
| 1 session | 4,198 | 3.8% lower | 0.001 | 2.4% lower | 4.9% lower |
| 21 sessions | 4,158 | 2.1% higher | 0.54 | 5.0% higher | the same |
| 5 sessions, calm days only | 2,494 | 1.8% lower | 0.44 | 1.0% higher | 4.7% lower |

The forecasts run from January 2010 to December 2026, and the second half begins on June 1, 2018. Of 5,027 sessions, 72 lacked an index value and were left out, 63 of them because of SKEW.

**The gauge.** For a week it said a fall of 4% had a chance of 4.8% on average, and 4.8% came. For one session it said 2.8% and 3.1% came, and for a month 6.2% and 6.4%. In the roughest fifth of evenings it was right for a week (14.9% said, 14.2% came) and too high for a month (15.2% and 10.8%). For a month it was hardly better than always naming the usual chance.

Before the 20 worst days since 2011 it said "rough" 17 times and "normal" three times. It says "rough" on 18% of all evenings. The three were February 5, 2018, September 13, 2022 and **November 5, 2026**, when it gave a fall of 2% a chance of 2.7%, a little less than usual.

**What to make of it.**

- It is a small gain in knowing how rough the next days get. It says nothing about direction and earns nothing by itself.
- The gain is clear for a day and a week. For a month the three signs did not help, and on calm days the gain could be luck.
- By the [table above](#what-each-result-means) the new model may now join the nightly log as a challenger. On December 28, 2026, the owner decided not to do that for the moment. The nightly forecast and the gauge keep the old model.
