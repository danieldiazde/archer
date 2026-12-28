# Tests from a form

Until December 2026 every idea needed its own program. Now an idea about dated events is one short file, the **form**. The same code finds the cases, measures them with the [common test](bench.md) and writes the result.

This makes tests cheap. **Saying that a signal exists stays hard**, and the rules below are there for that. They are fixed for every form.

It handles known information better. A form finds nothing new by itself. It lets Archer ask more questions in the time it has.

## What a form says

| Field | Meaning |
| --- | --- |
| `name`, `registered` | A short name and the day |
| `question`, `why` | What is claimed, and why the price would not show it yet |
| `signs` | One name for each sign, with the kinds of SEC filings that count as it, such as `8-K 4.02` or `S-3` |
| `quiet_days` | A filing counts if the company filed none of that sign in so many days before |
| `hold` | 5, 21 or 63 sessions. One number, never a list |
| `direction` | `buy`, `avoid`, or empty. If it is empty, the older years choose |

The forms and their results are in the [private runner](decisions/0014-forecast-host.md), in the folder `forms/`. Merging a form is the owner's permission to run it. Nothing else starts a test.

## How a sign is judged

1. **A case.** The filing is public on its filing date. The trade is at the next open and ends at the close `hold` sessions later. The value is the return beyond [similar stocks](bench.md#comparing-with-similar-stocks) on the same days.
2. **Search in the older years.** Filings from 2004 to 2014 are judged by the common test. Without a direction in the form, the average decides it here.
3. **Confirm in the recent years.** Filings from 2015 on stay closed. They are opened only for signs that passed the older years, in the same direction. Chance may do as well in 2.5% of draws, divided by the number of signs that were opened.

| Result of a sign | Meaning |
| --- | --- |
| `pass` | It passed both parts |
| `not repeated` | It passed the older years, but not the recent ones |
| `nothing found` | It did not pass the older years. Its recent years stay closed |
| `lead` | It passed both, but its recent years had been opened by an earlier test. It needs cases that nobody has used |
| `too few events` | Fewer than 100 usable cases, or too few separate periods |

The form passes if one of its signs does.

## What protects against luck

- **Many signs in one form are one family.** Without any real effect, about 1 in 20 signs passes the older years, because the direction is free. Each of these then has at most 2.5%, divided by their number. So the whole form passes by luck in at most about 1 of 40 cases, however many signs it holds.
- **A form has a fingerprint.** It is made from the signs, the days, the sessions and the direction. A form with the fingerprint of a finished one is refused. Any other change is a new attempt.
- **Nothing is tuned.** There is no list of holding periods and no best size of company. Results by trading group are shown and decide nothing.
- **Opened years are remembered.** The runner keeps a list of every kind of filing whose recent years were opened. Kinds that earlier studies used are on it from the start.

## The engine has to prove itself first

The [fair test of late reports](studies/late-filings-fair.md) kept every case with its return. Before a form may be judged, the engine measures the same notices again and compares them one by one. It stops unless

- at least 95% of the old cases are found, and at most 5% of the new ones were not among the old, up to the last day of the old study,
- at least 95% of the shared cases have the same return within one percentage point, and
- the average of each part differs by less than half a percentage point.

Yahoo corrects old prices now and then, and the SEC's list of companies changes, so a perfect match cannot be expected.

## The catalogue of cases

The same data gives a table of how often each kind of filing happened, by year and trading group. It uses dates and traded dollars, never a return. The group `tiny` holds stocks that trade from $0.2 to $2 million a day, too little for the tests. The [idea checker](ideas.md#the-checker) takes its number of cases from there if a card names its filings.

## What it cannot do

- **Companies that are gone are missing.** The list of companies is today's. Free prices end with a company. Both sides of a comparison come from the same list, but the worst cases are lost, so a warning sign looks weaker than it is and a reason to buy looks better.
- **It does not read.** The kind of a filing says little about what it says. An AI that reads can hand in its own list of stocks and days, and the same code judges it. But a model remembers the past, so its lists count only for days after its training.
- **Letters between the SEC and a company** are left out. They carry the date on which they were written, weeks before they become public.
- **A company also files forms about others**, such as a large holding in another company. The list does not say which case it is.
