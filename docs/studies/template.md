# <A question that can be answered with yes or no>

Registered <Month D, YYYY>, before <collecting any data, or computing any result>.

<!-- Copy this file, fill in every part, and commit it before the code. Then add a row to docs/decisions/0015-stopping-rule.md. See docs/building.md. -->

## Question

<What happens, to which stocks, over what time, and why anyone should expect it.>

<What would Archer know here that the price does not show yet?>

## What is known

| Source | Finding |
| --- | --- |
| <Link> | <Which stocks, which years, how large, after costs or before? Look for evidence against the idea too> |

## Plan

| Choice | Fixed value |
| --- | --- |
| Companies | <From which list, and what is left out> |
| Signal | <What counts, and when it is public> |
| Return | <From the first open after the signal to the close how many sessions later> |
| Comparison | <Similar stocks from the common test. If something else, why> |
| Test | <The common test: kind, sessions, smallest edge worth having> |
| Period | <From when to when, and which part is new to us> |
| Costs | <By trading group, or why none> |
| Prices | <From when, frozen once> |

**It passes** if <the rule>. **It fails** if <the rule>. Anything else is inconclusive.

<Secondary results. They cannot rescue the main one.>

## What each result means

| Result | What follows |
| --- | --- |
| Pass | <The next step> |
| Inconclusive | <The next step> |
| Fail | <What is dropped> |

## Is the comparison fair?

| Question | Answer |
| --- | --- |
| Where does each side come from? | <The same list, by the same rule?> |
| Does the choice know the future? | <Today's lists know who survived and who grew> |
| How else do the sides differ? | <Size, risk, trend, industry, and what the comparison takes out> |

## What it can detect

<How often does it pass without any effect, and with effects of several sizes? Run the test on invented data.>

| Effect | It passes |
| --- | --- |
| None | <%> |

## Known limits

- <What is missing, assumed or measured poorly, and in which direction that pushes the result>

## Run it

<The commands>

## Result

Not run yet.
