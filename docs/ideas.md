# Finding ideas, and asking the cheap questions first

A test costs days and one more [attempt](decisions/0015-stopping-rule.md#attempts-so-far), and every attempt makes a lucky pass more likely. So ideas come from facts, and simple arithmetic turns most of them away before anyone builds a test.

| Part | How often | Who | Result |
| --- | --- | --- | --- |
| [Briefing](#the-briefing) | Every week | Code | Facts that nobody has to invent |
| [Scout](#what-the-scout-may-read) | Every week | An AI outside this repository | A few written ideas, called cards |
| [Checker](#the-checker) | For every card | Code | `go`, `team`, `log` or `stop` |
| Choice | When there is time | The owner | At most one new test at a time |

Zero ideas is a good week. This helps Archer to choose tests. It is not new information itself.

## What research says about AI that finds ideas

| Source | Finding | Rule here |
| --- | --- | --- |
| [A test of AI-made strategies, 2026](https://arxiv.org/abs/2608.27734) | Every strategy failed once costs, luck and the number of tries were counted | Few ideas, written before any result, and every test counted |
| [A study of 4,000 AI ideas per topic](https://arxiv.org/abs/2409.04109) | About 5% were not repeats. AI judges agreed with experts little better than a coin | Feed it with facts, compare with every older idea, and never let an AI's grade decide |
| [Ideas before and after they were tried](https://arxiv.org/abs/2506.20803) | AI ideas looked better than human ones until someone carried them out | Judge ideas by tests |
| [Theories written by AI](https://www.nber.org/papers/w33363) | It wrote a convincing reason for each of 96 patterns that had been searched out of data | A good story proves nothing |
| [Returns after publication](https://doi.org/10.1111/jofi.12365), [a larger comparison](https://arxiv.org/abs/2212.10317) | Published effects were 26% smaller in later years and 58% smaller after publication. The larger study finds about half | Count half of any measured effect |
| [AI and past markets](https://arxiv.org/abs/2512.23847) | A model's forecasts were better where it probably remembered the outcome. After the end of its training that advantage was gone | Years that the scout remembers count as seen. Real proof needs new cases |

## The briefing

The [private runner](decisions/0014-forecast-host.md) writes it once a week. Each part says how much it looked at and how much would stand out by luck alone.

| Part | Question it raises | Code |
| --- | --- | --- |
| Surprises | Which stocks moved most against similar stocks, and what had they filed before? | [`companies/surprises.py`](../src/archer/companies/surprises.py) |
| Filings | Which kinds of SEC filings did more companies file than in any week of the past year? How many cases does a kind have in a year? | [`ideas/filings.py`](../src/archer/ideas/filings.py) |
| Misses | Where were Archer's own forecasts wrong in the same direction again and again? | [`ideas/misses.py`](../src/archer/ideas/misses.py) |
| Leads | Which side results of finished studies earned something after costs? | [`ideas/leads.py`](../src/archer/ideas/leads.py) |

Research papers are the fifth source. The scout reads those itself.

**A lead is a question.** The data that raised it cannot answer it. A test needs other stocks, other years or new cases.

## What the scout may read

The private runner keeps two files for whoever looks for the next idea. Code makes both of them.

| File | What it is for | What it must not be used for |
| --- | --- | --- |
| `memory/cases.json` | Counting. The scout passes it to the [checker](#counting-the-cases) | It holds no return, so many cases are no reason for an idea |
| `memory/tested.json` | Not asking twice. It lists every sign that a [form](test-forms.md) tested, its verdict and its average from 2004 to 2014 | Picking a sign because it nearly passed |

Search and confirmation stay apart only if whoever looks for ideas does not learn from the years that confirm. The rules for the scout:

1. **In the private runner, read only the [briefing](#the-briefing), `memory/cases.json` and `memory/tested.json`.** Numbers of the recent years are in `study/`, `jobs/done/`, `memory/proof.json`, on the status page and under "Result" on the page of a form. `tested.json` says whether a sign was repeated, not by how much.
2. **Look for the kinds of a new card in `tests` first.** If a form had one of them, the card says in `difference` what is new, and names the page of that form in `docs/studies/` as the closest study.
3. **Tested years are seen years.** `seen` gives them for each kind, such as `[2004, 2014]` after a search and `[2004, 2026]` after a confirmation. `seen_from` and `seen_to` of the card have to cover the years of all its kinds, and also the years behind the idea or its measured effect. Then the checker counts only what is left, which is often nothing but new cases.
4. **The same goes for what came along.** If `same_days` of an opened sign names a kind with half of the cases or more, the recent years of that kind are seen as well.

| What happens if the scout breaks a rule | |
| --- | --- |
| The same test again | The engine refuses it |
| A sign with a kind whose recent years were opened | It gets a `lead` at most, never a `pass` |
| A sign that did not pass the older years | Its recent years stay closed |
| A look at the recent years, wrong seen years on a card, or a kind that only came along (rules 1, 3 and 4) | **No code notices it.** The second reader and the owner have to, before a form is merged |

## The checker

```bash
uv run --frozen python -m archer.ideas cards.json
```

The file holds `{"cards": [...]}`. The fields of a card are in [`ideas/check.py`](../src/archer/ideas/check.py). Among them are a sentence that a test can prove wrong, the reason why the price does not show it yet, in a sentence and in [one word](#different-reasons), the best argument against it, who counted the cases, where someone looked for a measured effect, in which years it was found, and the closest study we already have. A card with a missing field is refused.

It asks:

1. **How many unseen cases are there?** Years that were used to find the effect do not count, unless the test uses other stocks. The running year counts as far as it has come.
2. **What is left of the effect?** Half of the measured one. A position that ends sooner gets only its share.
3. **Could our test see that?** With at least 100 cases and enough separate periods for the [common test](bench.md), it asks the [two questions](decisions/0022-team.md) of every study. Does the sign pay alone, after the cost of every trade? Does it know something, before costs? The costliest trading group counts, unless the card names a lower average cost and who counted it. The answer then repeats both.
4. **Is it a repeat?** It must name the closest study, or say why none is close.
5. **Is it free?** Anything that costs money goes to the owner.

| Answer | Meaning |
| --- | --- |
| `go` | A test on past data could show that it pays alone. Next is [step 2](building.md#the-steps) of building |
| `team` | A test could not show that it pays alone, but it could show that it knows something. Then it gets a place in the team. The same next step |
| `log` | Only unseen cases are missing, and at most three more years would bring them. Record it on paper every night |
| `stop` | Something above speaks against it, and the answer says what |

Each answer also says how often the test would show the effect if it is real, for both questions.

| | `go` | `team` |
| --- | --- | --- |
| Which ideas | All | Rankings with at least 100 stocks each time |
| What has to show | What is left after its own costs | What is there before costs |
| How often the test has to show it | 80% | 45% |
| Least size | 0.25% | 0.25%, and at most five such signs together have to leave 0.25% after costs |

**Why only large rankings.** Signs share their costs if they speak about the same stocks at the same time. Signs of rare events, and rankings of a few stocks, hardly ever meet in the same stock, so each of them pays for its own trades. Staying away from a stock costs nothing, so there both questions are one.

**Why 45%.** The team is tested again, on its own, after costs. So its members do not have to be certain, but luck must not outnumber them. In invented markets 3 to 5 of 100 worthless signs looked as if they knew something. If only one idea in ten is real, a test that shows 45% of the real ones lets in no more lucky signs than real ones. Nothing is given away, and 80% is asked for, in two cases: if nobody has measured the effect, because then it is a guess at its upper end, and with fewer than 15 separate periods, because then more worthless signs look good.

**Why five.** Signs that have nothing in common add up. Four of them earn twice as much as one, and pay the costs once. We know [five reasons](#different-reasons) why a price can be slow, so more than five such signs are not to be expected. Real signs overlap, so even five is hopeful.

**What a place is worth.** Not much alone. Four signs like the [first one](studies/foreign-sales.md) would leave 0.25% after costs, and a test of that team would show it in 22% of cases. For 80% it would take about nine such signs, or fewer strong ones. So a place in the team is a reason to keep a sign and never a promise.

These limits were fixed on December 30, 2026, before anyone had read the result of the [first study with two questions](studies/foreign-sales.md#result). But it was known where that study stands, and it stands right at the limit. If all of 2015 counts as unseen, the answer is `team` with 47%. A year of which a part was seen counts as seen, though. Then it is `log` with 44%, one year too early.

**What it changes.** For a ranking over 21 sessions of large and middle stocks, with 9,000 cases a year, an old study must have found at least this much in a month:

| Unseen years | To pay alone | For the team |
| --- | --- | --- |
| 5 | 2.84% | 1.21% |
| 12 | 2.19% | 0.78% |
| 22 | 1.88% | 0.68% |

Hardly any published effect reaches the first column, and some reach the second one. So the checker still turns most ideas away.

### Different reasons

Signs that are slow for the same reason can stop working on the same day. So every card names its reason in one word, before any test, and a [team](decisions/0022-team.md) needs three different ones.

| `reason` | Why the price is slow | Example |
| --- | --- | --- |
| `unread` | It is public, but hardly anyone looks | A late notice, a rewritten report |
| `unjoined` | Each fact is known, but nobody has put them together | Who sells in a country whose market fell |
| `forced` | Someone has to trade, whatever the price | A fund that has to sell |
| `crowd` | People overdo it | A jump without any news |
| `risk` | Others do not want to hold it, and pay whoever does | Stocks that fall most in a crisis |

It never looks at a result, so checking an idea is not an attempt. The answer is advice. The owner can test a stopped idea and writes down why.

**It believes the rest of the card.** It cannot know whether a source says what the card claims. A second reader has to check that, above all when a card says that nobody has measured the effect.

### Counting the cases

If the sign of an idea is a kind of SEC filing, the card names it in `filings`, such as `["8-K 4.02"]`. The checker then takes the number from the [catalogue of cases](test-forms.md#the-catalogue-of-cases), whatever the card says:

```bash
uv run --frozen python -m archer.ideas cards.json --cases <private runner>/memory/cases.json
```

- **Only usable cases count**, for the holding time and the trading group of the card. The answer names the candidates too.
- **Only full years that nobody has used count.** The running year would look too small. If every year is used, the last three full ones say how many new cases to expect.
- **Filings that come together count once.** A contract (`8-K 1.01`) and the debt that pays for it (`8-K 2.03`) are often one report. If a card names several kinds, the checker leaves out every case that another of these kinds came shortly before. With 120 quiet days its number is in no year and group higher than the true one, and often it is lower. A form with more quiet days has fewer cases. Adding up the kinds would promise a test that sees more than it does.
- **A kind that the catalogue does not list stops the count.** It is misspelled, it is [not collected](test-forms.md#what-it-cannot-do), or it has fewer than 300 candidates in all years.
- **A form is harder than the checker says.** The checker asks about one test on all unseen years. A [form](test-forms.md) has to pass twice, in fewer years each time. The [first plan](studies/filing-sweep.md#what-it-can-detect) shows how much that costs.

### Ideas that nobody has measured

New information often has no measured effect, because nobody has looked. Such an idea can still go. Then the checker assumes 0.75% for 5 sessions, 1.50% for 21 and 2.50% for 63, and takes the costs off. That is our judgement. Half of the largest published effects that we have gone after was 2.35% in a month and 2.50% in three.

Even so, it needs many cases. The numbers are rounded up to the next 50. A dash means that no number of cases is enough.

| Cases a year needed, large stocks | 2 unseen years | 5 years | 12 years |
| --- | --- | --- | --- |
| Avoid, held 5 sessions | 1,300 | 350 | 150 |
| Avoid, 21 | – | 950 | 150 |
| Avoid, 63 | – | – | – |
| Buy, 5 | 2,500 | 500 | 200 |
| Buy, 21 | – | 1,950 | 200 |
| Buy, 63 | – | – | – |
| Ranking, 5 | 16,250, for the team 5,500 | 3,700 | 1,350 |
| Ranking, 21 | 43,550, for the team 7,100 | 1,800, for the team 1,200 | 600 |
| Ranking, 63 | – | – | 1,900, for the team 1,250 |

So short holding times are easier to test than long ones. If an AI has to judge the texts, only cases after the end of its training are unseen. A fact that it copies from a dated text, such as a country or a customer, [uses up no year](decisions/0022-team.md#decision). With judgements only a few shapes can reach `log`: holding for 5 sessions, or a ranking over 21 sessions with several thousand cases a year. Anything slower needs the owner to say that it is worth the wait.

### How it knows what a test can see

Cases of the same weeks move together, so ten times the cases do not give ten times the knowledge. The formula adds two kinds of noise:

> smallest visible effect = 2.8 × spread × √(1 / cases + 0.04 × sessions held / sessions in the test)

In a ranking only the best and the worst fifth count, so `1 / cases` becomes `10 / cases`.

The spread is how much one case differs from the next. These are the middles of our finished studies.

| Sessions held | 5 | 21 | 63 |
| --- | --- | --- | --- |
| Single events (`buy`, `avoid`) | 9.5% | 18% | 31% |
| `ranking` | 7.4% | 11% | 23% |

A card may name another spread with its source, but not less than 0.6 of these. The 0.04 is fitted to six results of two finished studies with eleven years of data each. There the formula is off by at most a quarter, and a [test](../tests/test_idea_check.py) checks that. Parts of the same studies are off by up to 1.6 times. [Foreign sales](studies/foreign-sales.md#result), which came later, was seen 1.3 times as clearly as expected over 21 sessions and more than twice as clearly over 63. So for some rankings held for a quarter the checker is too strict. One study is no reason to change the formula, so the next ones are compared in the same way.

In simulated markets the common test passed 77% to 85% of the time where the formula says 80%. Two things make it worse than that. If all cases fall into a few weeks of the year, 80% became about 60%. And with fewer than 15 separate periods, worthless ideas pass more often than they should, so the checker warns.

### What it says about our own past

The same questions, with what was known before each test.

| Study | Unseen cases | Expected | Visible from | Checker | What happened |
| --- | --- | --- | --- | --- | --- |
| [Crowd jumps](studies/crowd-jumps.md) | 1,348 | 2.35% | 1.68% | `go` | Passed, then not confirmed |
| [Late reports](studies/late-filings-fair.md) | 599 | 2.50% | 4.34% | `stop` | Inconclusive |
| [AI reader, one season](studies/unseen-releases.md), large and middle stocks | 1,927 | Unmeasured | 4.20% | `stop`, now `log` | Inconclusive, season 2 follows |
| [Rewritten reports](studies/report-changes.md) | 5,326 | 0.00% | 7.06% | `stop` | Inconclusive |
| [Small buyback offers](studies/small-offers.md) | 18 | Unmeasured | 11.92% | `stop` | Inconclusive |
| [World news through foreign sales](studies/foreign-sales.md) | About 110,000 | 0.40% before costs, −0.15% after | 0.59% | `stop`, now `log` or `team` | Inconclusive |

"Now" means with the second question, since December 30, 2026. It changes two lines. World news stands right at the limit, as said above. And in about two years enough releases could show whether the AI's ranking knows something, though not that it pays.

This is an illustration and no proof. The cards were written afterwards, and the spreads come from the same studies.

The line about the AI reader matters for what comes next. If its best picks really earn 1% more in a month after costs, the test needs about five years of releases to show it. Two seasons can only show a much larger edge, so another unclear answer is likely.

### The first new idea

"Avoid companies that stay silent on their usual earnings day" was the next candidate, because it has many cases. The checker disagreed.

- **Cases.** Among 911 companies of the [earnings study](studies/earnings-drift.md), about 125 a year were at least 8 sessions later than the year before. No price was looked at. For all liquid companies that makes about 375 a year.
- **Effect.** Companies that moved their date forward [beat those that moved it back by 2.6%](https://wallstreethorizon.com/news/So) in the next month. One side is about half of that, 1.3%. Half of it again leaves 0.65%.
- **Answer.** `stop`. In twelve years the test sees 1.13% or more. If the effect is real, it would show in 36% of cases.

## Is the scout worth keeping?

The owner's private idea list says for every week how many ideas were written and how many were left, and what became of each. After ten tested ideas from the scout, or on July 1, 2027, whichever comes first, compare its share of passes with the share of all other ideas. If it is not better than ideas from papers and from the owner, it stops.

That takes long. An [exam with 30 tasks](exam.md) says sooner whether an agent can do the parts of the work that have a right answer.
