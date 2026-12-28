# The company table

One row for every US company that Archer could trade, with its prices and its reported figures **as they were known on one day**. The [stock score](stock-score.md) ranks these rows, and the AI arm will later. The table itself recommends nothing.

## Run it

```sh
export SEC_CONTACT="Your Name you@example.com"
uv run --frozen python -m archer.companies runs/companies/2026-12
```

For a short check on a few companies, call `table.build` with `only` set to their tickers. Use a new folder for every table. A run that stops continues where it was. The first run can take an hour, because the SEC limits the speed. It needs no key and costs nothing. Results go to `table.csv`.

## Who is in it

| Step | Rule |
| --- | --- |
| Listed | On the SEC's list with a stock exchange. New exchanges count at once. A fixed list of names had left out Energy Transfer and others that moved to the Texas Stock Exchange |
| Traded | At least $2 million a day in the usual session, over the last 63 sessions. All 63 must have complete prices that are [not broken](studies/crowd-jumps-revision.md) |
| Not a fund | No commodity or crypto fund (industry code 6221), no name with the word ETF, and no name ending in "Fund" under industry code 6199. Lenders to small companies, real estate trusts and banks with "Trust" in their name stay |
| Reporting | A 10-K (annual report) or 10-Q (quarterly report) whose period ended in the last 270 days. This leaves out foreign companies that use other forms |

The report counts how many companies each step leaves out. For funds, and for companies kept without a market value, it also names up to 40 tickers for each reason.

## What it holds

| Columns | Meaning |
| --- | --- |
| `group`, `usual_dollars` | Trading group of the [earnings study](studies/earnings-drift.md) and the median dollars traded a day |
| `market_cap` | Shares outstanding times the closing price, [checked](#how-it-checks-the-market-value) |
| `month_return`, `year_return` | Last 21 sessions, and the 231 sessions before them |
| `volatility` | Daily, over the last 252 sessions |
| `revenue`, `gross_profit`, `net_income`, `operating_cash` | Total of the last twelve reported months |
| `assets`, `equity` | At the end of the newest reported period |
| `revenue_before`, `assets_before` | The same, one year earlier |
| `period_end`, `filed` | End of the newest period, and the last filing date behind the row |

## How it checks the market value

A market value is a share count times a price. Share counts in the reports can be wrong. In the first real table, a company worth less than one billion appeared as worth 533 billion (TBLA).

A second source catches this. The cover of every annual report states the **public float**: the value in dollars of all shares held by outsiders (not by insiders such as founders and managers), on one day in the middle of that fiscal year. Dividing it by the closing price of that day gives a number of public shares.

- A share count fits if it is between 0.6 and 10 times the public shares. Outsiders cannot hold more than all shares. The room below 1 covers buybacks and a price from a slightly different day. The room up to 10 covers companies that insiders mostly own.
- The table tries the counts in turn and takes the first one that fits. If none fits, the market value stays empty.
- A count more than 1.5 times larger than the one taken means that shares may be missing. The value then stays empty. A larger count outside the float counts too, because the float can be older than a merger. Only one more than 500 times larger is ignored, as a number typed in the wrong unit.
- The price is the last close of the calendar month nearest to the float's day, at most 20 days away. Only a float filed before the table's day counts.
- Without a float or such a price, there is no check against it. The 1.5 rule still applies, and counts that differ by more than five times in either direction also leave the value empty.

A value that is impossible given the trading or the books also stays empty. In the report, `checked_by_float` counts the market values that had this check, and `without_float` those that did not.

## When others own much of the company

Many companies list one class of shares and leave another class, or units of a partnership below them, with insiders. The reported profit and cash flow belong to the whole company. The listed shares are a part of it. Their value next to the whole company's cash flow would look far too cheap.

The market value stays empty, with the reason `others own much of it`, when outsiders of the listed company own more than a quarter. The table sees this in two ways:

- On the balance sheet: their part (`MinorityInterest`, plus the redeemable kind) is more than a quarter of all equity. It also counts if all equity is zero or negative, or unknown. It does not count if their part is below a tenth of the company's market value. Years of buybacks can leave a healthy company almost without equity, and then a tiny part looks like a large one.
- In the last twelve months: more than a quarter of the whole profit or loss is theirs. This is only asked if that profit or loss is at least 1% of assets.

With the figures of December 22, 2026, the first way empties 58 companies. The second has not been counted on real data. This is accepted. For them the figures of the whole and the value of a part cannot be compared.

## The last check

`archer.companies.check.against` compares the table with published market values of at least 15 companies. It can be told that some of them may be empty. These are known traps, such as a company that lists only one of its classes.

- A company fails if its value is missing or off by more than a factor of 1.5. First every ratio is divided by the middle ratio of all of them, so that a market that rose or fell does not stop a good table.
- More than three failures are a problem. So is one value more than 5 times off.
- A known trap may have no value. If it has one that does not match, that alone is a problem. Traps do not count towards the 15 or the middle ratio.
- A middle ratio below 1/1.5 or above 1.5 is a problem. If the market itself moved that far, the published values are too old.

It returns the problems and every company that failed. Building the table does not run this check by itself.

## The biggest surprises

```sh
uv run --frozen python -m archer.companies.surprises <table.csv> <out.json>
```

It lists the 25 stocks that rose and the 25 that fell most against similar stocks in the 21 sessions that end on the second newest finished session. Funds and thin stocks are left out. Each comes with what the company had filed from 90 days before those sessions up to the close of its biggest day, at most eight filings, and the number of insider reports (Form 4) in that time. Someone reads them and asks which sign was there. It needs `SEC_CONTACT`, and prices of every company in the table.

**The list only gives ideas. It tests nothing.** The stocks were chosen because of how they moved, so an idea that comes from it must be tested on other stocks or other years.

A company page that fails leaves an empty list and a note. Five in a row stop the run. A company that files very much may have older filings on further pages, which are not read. A note says so.

## Companies with a new number

The SEC files everything under a company number. A company that moves under a new parent can get a new number and seem to have no past. A short dated list in `table.py` joins the old number's figures to the new one. It holds Exxon, which moved on July 1, 2026. Only what the old number filed before that day is used.

The report lists large and middle companies that have no figures from a year earlier under `short_history`. New listings and spin-offs are among them. A person looks for moved companies there and adds them.

## How it avoids hindsight

- The table describes the day before the last session, because the newest closes can still be blank.
- The SEC stores each number with its filing date. A number counts only if it was **filed before that day**. If a company later corrects a period, the old number stays in older tables.
- All reported figures of a row belong to one period. If one is missing for that period, it stays empty.
- Quarterly reports give totals since the start of the fiscal year. The last twelve months are the last full year, plus the newest months, minus the same months a year before.

## Known limits

- **Names differ between companies.** The table tries a few names for each figure, the broadest first. Banks and insurers often have no usable revenue or gross profit. Compare them only with each other.
- **Share counts are still the weakest part.** A company can report only one of its classes of shares everywhere. If no count is larger, and the balance sheet and profit show no part for others, the value is too small. The float does not show this when insiders hold the missing class.
- **Some right values stay empty.** Visa and Hershey (V, HSY) have several classes and no count that the table can use. A float typed 1,000 times too large or too small empties a right value. So does a company whose counts differ for a good reason.
- **New shares come late.** A company that issued many shares after its newest report still looks too cheap until the next report.
- **Foreign companies** whose US shares stand for several ordinary ones can still be too large. The check only catches it when the count ends up more than 10 times the public shares.
- **The float can be old**, up to about 20 months. A company that has issued or bought back very many shares since then can lose a correct value. A company with no float, or one whose float is older than the prices kept, has no float check.
- **Some reports date their float wrongly**, for example half a year late. The price then belongs to another day. A large price move in between can block a correct count or pass a wrong one.
- **Funds** that match none of the three rules can stay in.
- **A one-time gain can make a company look cheap.** Through profit, it touches one of three measures in one of the four parts of the [stock score](stock-score.md), so it moves the score by at most about 8 points of 100. The limit is about 13 points when only two of the three measures are known. The gain also raises assets and equity, which can move the score a little more.
- It lists companies that trade today. Old tables built from it would miss those that failed.

## State

Built once on real companies, on December 22, 2026, with 2,787 companies. Its market values were compared with 57 published ones: 50 agreed within 10%, one was missing and six were far off. The comparison also led to funds in the list and to a company that had lost its history with a new number. The fixes are described above.

The repaired version ran on December 25, 2026, for December 23, with 2,750 companies. Of the 57 published values, 51 agreed within 10%, and the other six were left empty because their share counts could not be trusted. None was far off. 61 funds were left out.
