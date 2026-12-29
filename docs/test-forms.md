# Tests from a form

Until December 2026 every idea needed its own program. Now an idea about dated events is one short file, the **form**. The same code finds the cases, measures them with the [common test](bench.md) and writes the result.

This makes tests cheap. **Saying that a signal exists stays hard**, and the rules below are there for that. They are fixed for every form. Independent reviews changed some of them on December 28 and 29, 2026, before any result existed.

It handles known information better. A form finds nothing new by itself. It lets Archer ask more questions in the time it has.

## What a form says

| Field | Meaning |
| --- | --- |
| `name`, `registered` | A short name and the day |
| `question`, `why` | What is claimed, and why the price would not show it yet |
| `signs` | One name for each sign, with the kinds of SEC filings that count as it, such as `8-K 4.02` or `S-3` |
| `quiet_days` | A filing counts if the company filed none of that sign in so many days before. They have to cover the holding time (11, 34 or 96 days), so that no two cases of one company overlap |
| `hold` | 5, 21 or 63 sessions. One number, never a list |
| `direction` | `buy`, `avoid`, or empty. If it is empty, the older years choose |

The forms and their results are in the [private runner](decisions/0014-forecast-host.md), in the folder `forms/`. Merging a form is the owner's permission to run it. Nothing else starts a test.

## How a sign is judged

1. **A case.** A filing is public on its filing date, or on the day it came in if that is later. The trade is at the next open and ends at the close of the last of `hold` sessions. The value is the return beyond [similar stocks](bench.md#comparing-with-similar-stocks) on the same days.
2. **Search in the older years.** Filings from 2004 to 2014 are judged by the common test, if their holding time ends by December 31, 2014. No later price is read. Without a direction in the form, the average decides it here.
3. **Confirm in the recent years.** Filings from 2015 on stay closed. The first of them is bought at the open of January 2, 2015, so the two parts share no day. They are opened only for signs that passed the older years, in the same direction. The common test usually leaves 2.5% to luck. Here the opened signs share these 2.5%, in the range of the result and in the comparison with random stocks.

| Result of a sign | Meaning |
| --- | --- |
| `pass` | It passed both parts |
| `not repeated` | It passed the older years, but not the recent ones |
| `nothing found` | It did not pass the older years. Its recent years stay closed |
| `lead` | It passed both, but it is a reason to buy, or an earlier test had opened its recent years. It needs new cases, from after the test |
| `too few events` | Fewer than 100 usable cases, or too few separate periods |

The form gets the best result of its signs, in this order: `pass`, `lead`, `not repeated` (then the form is `inconclusive`), `nothing found` (then it is a `fail`), `too few events`.

## What protects against luck

- **Many signs in one form are one family.** Without any real effect, about 1 in 20 signs passes the older years, because the direction is free. These then share 2.5% in the recent years. So a whole form gets a pass or a lead by luck in at most about 1 of 40 cases, however many signs it holds.
- **A form has a fingerprint.** It is made from the signs, the days, the sessions and the direction. A form with the fingerprint of a finished one is refused. Any other change is a new attempt.
- **Nothing is tuned.** There is no list of holding periods and no best size of company. Results by trading group are shown and decide nothing.
- **Opened years are remembered.** The runner keeps a list of every kind of filing whose recent years were opened. Kinds that earlier studies used are on it from the start.
- **Known signs explain their own cases.** Stocks drift after a [late notice](studies/late-filings-fair.md) and after earnings. So a filing does not count on the day of an earnings report (`8-K 2.02`) or in the 91 days after a late notice, unless the sign is that kind itself.
- **Reports can hold several events.** For every opened sign the result names what else came on the days of its cases, if it came with at least a tenth of them.
- **A mistake does not use up the run.** A form is refused before judging if one of its signs has no case at all in the older years.

## The engine has to find an old result again

The [fair test of late reports](studies/late-filings-fair.md) kept every case with its return. Before a form may be judged, the engine measures the same notices again and compares them one by one, up to the last day of the old study. It stops unless

- at least 80% of the cases are in both lists,
- at least 95% of these shared cases have the same return within two percentage points, and
- their average differs by less than half a percentage point in each part.

The SEC's list loses some companies and gains others every month, so the lists cannot be equal. A company that leaves also changes the average of the stocks it was compared with, and Yahoo corrects old prices now and then. So the returns cannot be equal either.

**This check keeps the dates of the old study.** That study read prices until April 2015 for its last cases of 2014. A test never does.

This shows that the engine reads filings, picks cases and measures returns as an older program did. It covers one sign and one holding time. The other rules are tested on invented markets.

## The catalogue of cases

The same data gives a table of how often each kind of filing happened, by year and trading group, with 120 quiet days and the rule for known signs. It holds three things for every kind:

| Entry | Meaning |
| --- | --- |
| `candidates` | The cases of all stocks that trade at least $0.2 million on a usual day and had a full quarter of prices before. The group `tiny` holds those below $2 million, too little for the tests |
| `usable` | The cases that a test would really count, for 5, 21 and 63 sessions. The whole return is known, it ends within its part, and there are enough similar stocks |
| `interrupted` | For each other kind, how many of the candidates are no case of their own if one sign holds both kinds, because the other filing came in the 120 days before. If both came on one day, one of the two keeps the case |

Counting the usable cases asks whether a return exists. Its size is never looked at.

The [idea checker](ideas.md#counting-the-cases) takes its number of cases from there. How the scout may use the table and the memory of earlier tests is in [Finding ideas](ideas.md#what-the-scout-may-read).

## What it cannot do

- **Companies that are gone are missing.** The list of companies is today's, and free prices end with a company. A company that survived a bad sign did better than one that did not. So a sign of risky companies usually looks too good, in both periods, and a sign to `buy` is never more than a lead. **The error can also go the other way.** If companies with a sign fail less often than others, or are bought more often, the sign looks too bad. In a rough model this was worth 0.05% to 0.5% a month. So a warning by a sign of safe or often bought companies needs new cases too, before anyone relies on it.
- **It does not read.** The kind of a filing says little about what it says. An AI that reads needs a split of its own. A model remembers the past, so only days after its training count, and then there are no older years to search in.
- **Letters between the SEC and a company** are left out. They carry the date on which they were written, weeks before they become public.
- **The first months of event reports do not count.** Their item numbers exist since August 23, 2004. Nobody can see what a company reported in the quiet days before, so those signs start when the first quiet days are over.
- **A company also files forms about others**, such as a large holding in another company. The list does not say which case it is.
