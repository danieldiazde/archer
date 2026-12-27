# What Archer did before it looked at stocks

Archer began in July 2026 as a study of how much the S&P 500 swings. In December it first tried rules on six funds, and then moved to [all liquid US stocks](decisions/0017-stock-universe.md). Nothing runs the older code any more, so it was [removed on December 26, 2026](decisions/0020-only-what-runs.md). The results stay on this page, and every link leads to the exact version that produced them.

| Work | Question | What came out |
| --- | --- | --- |
| [Volatility study](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/forecast.md), July 2026, also saved as [v0.2-forecast](https://github.com/danieldiazde/archer/tree/v0.2-forecast) | Which of four models best forecasts how much the S&P 500 will move over the next 21 sessions? | HAR, a regression on the past day, week and month. Over 3,129 forecasts from 2014 to 2026 its error (QLIKE) was 25.7% lower than that of the average of the last 22 sessions (p = 0.0039). Its lead over the two other models could be luck |
| [Six funds](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/core.md), December 2026 | Is it better to sell a fund that fell over the past year? | No. From 2017 to 2025, equal parts of all six earned 9.49% a year with a worst fall of 21.61%. Selling the falling ones earned 6.00%, with a worst fall of 16.95%. The six funds were chosen with hindsight |
| [Five paper books](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/core.md#start-here), December 2026 | How do those rules do from now on? | No answer. The books had no schedule, and a missed session ends a series |
| [Search on invented data](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/research-benchmark.md), December 2026 | How should a researcher choose what to try next? | Confirm with fresh data. Without that, 81% of the searches adopted a harmful change where nothing worked. With a strict confirmation it was 2.55%, and most real gains were missed too |

Three tools went as well: [accounts in pesos](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/capital.md) with currency costs and fixed bills, [lists of members by date](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/point-in-time.md), and an [inspector](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/operations.md) for old decisions and price feeds.

One part of that time still runs: the nightly forecasts for six funds, which use the HAR model ([forecast log](forecast-log.md)).

## Lessons that still count

| Lesson | What to do about it |
| --- | --- |
| A better forecast of risk can come with a worse portfolio | Look at what the portfolio holds, trades and pays, not only at the forecast |
| Costs can turn a ranking around. Checking the trend every day looked best before costs and lost to checking every five days after them | Count costs from the first test on |
| An example written by the author proves the author's own assumptions | Try cases that someone else made up |
| A hard limit can hide that a decision was bad | Keep the first draft beside the limited one |
| More information can cost more than it changes | Count how often it changes a decision |

## Run the old code

```sh
git worktree add ../archer-old bf289a0079d027e82f24415326307c63b62b95aa
cd ../archer-old && uv sync --locked --all-extras --dev
```

Its guides describe the commands. A private paper book can only be read or continued with that version.
