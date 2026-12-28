# How Archer works

Archer is spread over two repositories.

| Repository | Holds | Who can see it |
| --- | --- | --- |
| `archer`, this one | The code, the plans of all studies and their results | Everyone |
| `archer-runs` | The schedules, the prices, every forecast and the exact version of the code that runs | Only the owner |

GitHub starts the private one every night. It installs one fixed version of this code, runs it, and saves what came out.

```mermaid
flowchart TD
    S["Sources: company filings (SEC), daily prices (Yahoo), AI model"] --> N["Nightly runs"]
    S --> T["Company table and stock score, every four weeks"]
    S --> B["Weekly briefing for the idea scout"]
    B --> C["Idea checker, then the owner chooses"]
    C --> J["Studies of the past, one after the other"]
    N --> L[("Logs that only grow")]
    T --> L
    J --> R[("One result per study")]
    L --> P["Status page for the owner"]
    R --> P
    R --> B
```

## The parts

| Part | What it does | Code | Guide |
| --- | --- | --- | --- |
| Filings | Asks the SEC for lists, times and texts, at the pace it allows | [edgar.py](../src/archer/events/edgar.py) | |
| Prices | Daily prices in one scale, trading days, and a rule for broken prices | [daily.py](../src/archer/data/daily.py), [sessions.py](../src/archer/sessions.py), [prices.py](../src/archer/events/prices.py) | [The rule](studies/crowd-jumps-revision.md#the-rule) |
| Company table | One row per US company that trades enough, as known on one day | [companies/](../src/archer/companies/) | [Company table](company-table.md) |
| Stock score | Ranks those companies with one fixed formula | [score.py](../src/archer/companies/score.py), [stocks.py](../src/archer/forecasts/stocks.py) | [Stock score](stock-score.md) |
| Paper portfolio | Follows the best 40 inside fixed limits | [holdings.py](../src/archer/forecasts/holdings.py) | [Paper portfolio](paper-portfolio.md) |
| Forecast log | Keeps every forecast from before its outcome, and scores it | [log.py](../src/archer/forecasts/log.py) | [Forecast log](forecast-log.md) |
| AI reader | Answers fixed questions about a text, within a monthly limit | [reader/](../src/archer/reader/) | [Decision 0016](decisions/0016-release-reader.md) |
| Studies | Test one idea each on the past, once | [events/](../src/archer/events/) | [How Archer builds](building.md) |
| Market gauge | Turns the nightly risk forecast of SPY into the chance of a large fall | [gauge.py](../src/archer/forecasts/gauge.py) | [Market gauge](gauge.md) |
| New listings | Follows every company that goes public for two years | [listings.py](../src/archer/events/listings.py) | [New listings](listings.md) |
| Ideas | Writes the weekly briefing for the scout, and turns away ideas that no test could answer | [ideas/](../src/archer/ideas/), [surprises.py](../src/archer/companies/surprises.py) | [Ideas](ideas.md) |
| Exam | Compares agents that look for ideas, on tasks with a right answer | [exam.py](../src/archer/ideas/exam.py) | [Exam](exam.md) |
| Tests from a form | Finds the cases of an idea about SEC filings and judges them, without code of its own | [form.py](../src/archer/events/form.py) | [Tests from a form](test-forms.md) |
| Common test | Judges every new idea about stocks in the same way | [bench.py](../src/archer/events/bench.py) | [Common test](bench.md) |

## Follow a forecast

1. **Collect.** After the close, the run asks for the new filings or prices.
2. **Settle.** Questions whose time is over get their outcome.
3. **Answer.** Each arm, meaning each way of answering, gives its number or abstains.
4. **Lock.** The answers are written down before the market opens. After the open, nothing is accepted any more.
5. **Save.** The rows go to the private repository, whose history shows when they arrived.

A forecast never changes. A better method gets a new version and runs beside the old one.

## Follow a study

1. **Ask.** The [checker](ideas.md#the-checker) says whether a test could answer the question at all.
2. **Plan.** The rule for pass and fail is fixed and published before the code.
3. **Collect.** Filings and prices are saved once and never change afterwards, so a repeat gives the same result.
4. **Measure.** The common test compares the stocks with similar ones, after costs, and asks how often luck does as well. This happens once.
5. **Write down.** The result goes on the plan's page and into the [list of attempts](decisions/0015-stopping-rule.md#attempts-so-far), whatever it is.

## Rules that hold everywhere

- Nothing may use information from after the moment of the decision.
- A missing number stays missing. It is never guessed.
- One run writes to a log at a time. Every run can stop at any point and be started again.
- Money for the AI is written down before it is spent.
- Every forecast is saved with a fingerprint of the code that made it ([version.py](../src/archer/version.py)).

## Where things are kept

| Place | Content |
| --- | --- |
| A work folder under `runs/`, ignored by Git | Everything that a command downloads or computes when you run it yourself |
| The private repository | The official logs, tables, portfolios and results, as text that Git can compare |
| This repository | Code and documents. Never prices, forecasts or keys |

The database of a log is built again from its text files on every run, so a restore is tested every night ([decision 0014](decisions/0014-forecast-host.md)).

## What is missing

Forecasts do not feed the paper portfolio yet, because none has passed. When one does, it gets its own version of the portfolio next to the present one ([decision 0018](decisions/0018-paper-portfolio.md)). Real orders are outside this design.
