# The market gauge

The gauge says how large a fall of the US stock market could get, and how likely that is compared with a normal day. **It never says whether the market will rise or fall.** A rough market has large rises too.

It handles known information better. It cannot earn money by itself. Its use is to know how much could be lost, and to expect rough days.

## How to read it

The [status page](decisions/0014-forecast-host.md) shows three lines, for one day, one week and one month:

| It says | Meaning |
| --- | --- |
| Falls by at least | A fixed size: 2% in one session, 4% within 5 and 8% within 21, from today's close to any close in that time |
| Chance now | How often that happens when the market is as rough as today |
| On average | How often it happened over the whole period, crises included. Most evenings lie below it |
| One time in 20, more than | How deep the worst twentieth of such cases went |

The word at the top compares tonight with all evenings from about 2010 to 2026, by the forecast for the next week: **calm** for the quietest third, **rough** for the roughest fifth, otherwise **normal**.

A rough evening is common before a very bad day, but most rough evenings are followed by nothing special.

## How it works

1. Every night the [forecast log](forecast-log.md) forecasts the size of the next moves of SPY, from recent moves and the VIX.
2. A [run over the past](studies/market-signs.md) measured how deep SPY fell after each such forecast, in units of the forecast.
3. The gauge scales those past falls to tonight's forecast and counts how many reach the fixed size.

So it needs no model of what a crash looks like. It only assumes that falls after a rough forecast resemble earlier ones, scaled. Dividends count as part of the price. The [code](../src/archer/forecasts/gauge.py) is short.

## What it cannot do

- **See the first day of a crisis.** It called the evening rough before 17 of the [20 worst days](studies/market-signs.md#result) since 2011, but nearly all of those came after the trouble had begun.
- **See sudden news.** On November 4, 2026, one evening before a fall of 4.4%, [insurance had become cheaper](https://www.home.saxo/en-mena/content/articles/options/vote-premium-drains-from-the-front---options-brief---5-november-2026-05112026), and the VIX stood close to its middle value since 2010. That evening the gauge said "normal".
- **See how option dealers stand.** Their hedging [made November 5 worse](https://spotgamma.com/negative-gamma-selloff-november-opex/). The free history that others use may not be collected by a script without permission, and a [careful test](https://tim.bai.uno/does-high-gex-mean-a-quiet-tomorrow-i-tested-it-once/) found that it hardly adds to what the VIX already says.
- **Be exact.** From 2011 to 2026 it said a weekly fall of 4% had a chance of 4.8% on average, and 4.8% came. For a month it was [hardly better](studies/market-signs.md#result) than always naming the usual chance. The nightly forecasts also learn from fewer years than the run over the past, which shifts the chances a little.
- **Change a position.** The [paper portfolio](paper-portfolio.md) does not read it. That would need a decision of the owner.
