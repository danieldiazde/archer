# How Archer builds

Every idea about stocks and every larger change goes through the same eight steps. Most of them are here because a mistake got through without them. Small changes [need fewer](#how-much-a-change-needs).

## The steps

1. **Ask whether it is new information.** Could Archer know something that the price does not show yet, or does it only handle known information better? Say which, and [prefer the first](roadmap.md#new-information-first).
2. **Collect what is known, also against the idea.** Who tried it, in which years, and what was left after costs? Then let the [checker](ideas.md#the-checker) say whether so many cases can show it. If not, stop here.
3. **Fix the plan before anyone looks at a result.** Copy the [template](studies/template.md). It asks for the rule that decides between pass, fail and inconclusive, what follows from each, how both sides of the comparison were chosen, and how small an effect the test can see. A sign that has to be traded gets [two questions](decisions/0022-team.md): does it know something, and does it pay alone? Commit it before the code, and add a row to the [list of attempts](decisions/0015-stopping-rule.md#attempts-so-far). A later change names its day and what was known by then.
4. **Build small pieces, apart from each other.** Each has a short written task: the goal, the functions that others will call, and the cases that must be tested.
5. **Let someone else try to break it.** The reviewer did not build it, starts from the goal and [asks these questions](#what-a-reviewer-asks). A second calculation, written in another way, has to agree.
6. **Plant bugs.** Put known mistakes into a copy of the code and see whether a test fails. Every bug that escaped gets [an entry](verification.md#when-a-bug-escapes).
7. **Try a few real companies before the merge.** Invented data only holds what someone imagined. The [private runner](decisions/0014-forecast-host.md) does this before it moves to a new version.
8. **Merge, run once, write it down.** The result goes into the plan's own page, whatever it is, and the attempt counts. Another try needs another plan. Code that nothing uses afterwards [goes](decisions/0020-only-what-runs.md).

## What a reviewer asks

- **Both sides.** Do both sides of a comparison come from the same list, by the same rule?
- **The future.** Does any price, filing, list or limit come from after the decision? A list of today's companies already knows who survived.
- **Luck.** Does it call noise a success? Try it on invented data with nothing to find.
- **Blindness.** Does it find an effect that was put there?
- **Money.** Are costs, dividends and splits counted exactly once?
- **Interruptions.** What if it stops in the middle, runs twice, or the source answers late, wrongly or not at all?
- **Reality.** How do real pages and prices differ from the invented ones, and what breaks first?
- **Tests.** Change one line in a harmful way. Does a test fail?
- **Words.** Does the text claim more than the numbers show, or something else than the code does?

## What went wrong before

| What happened | What came of it |
| --- | --- |
| A [first study](studies/crowd-jumps.md) passed, and its [repeat](studies/crowd-jumps-repeat.md) in other companies did not | One pass earns only a repeat |
| One [broken price](studies/crowd-jumps-revision.md) decided the average of a whole study | A rule for such prices, fixed before its effect was known |
| The first real [company table](company-table.md) lacked every company on a new stock exchange | Step 7, and published values that each table is held against |
| [Late reports](studies/late-filings.md#result) passed, but they were compared with companies that are large today and so had done well | A part of the template about both sides, and a [fair repeat](studies/late-filings-fair.md) |
| A [test of signed orders](roadmap.md#ideas-without-a-plan-yet) was agreed before anyone asked what it could show. It would have missed the known effect nine times in ten | The last question of step 2 |

## How much a change needs

| Change | Steps |
| --- | --- |
| Words, links, formatting | 8 |
| A fix | A test that fails without it, then 8. Also 5 and 6 if it touches money, results or forecasts |
| A new nightly job or log | 1 and 4 to 8 |
| A [form](test-forms.md) | 1, 2 |
| Another idea about stocks | All |

A [test](../tests/test_studies.py) checks every plan for its date, its rule and its row in the list of attempts, and every new one for all parts of the template. The other steps depend on whoever builds.
