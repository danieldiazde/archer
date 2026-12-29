# The exam for research agents

An AI outside this repository [looks for ideas](ideas.md) every week. This exam asks how good it is at the parts of that work which have a right answer, so that two agents can be compared before one of them does the job.

It handles known information better. It finds no idea by itself, and a good result does not show that an agent's ideas earn money.

**The rules below were fixed on December 28, 2026, before any agent had sat the exam.** Two independent reviews led to changes on the same day, also before the first sitting. The tasks and their answers are in the private repository.

## What it asks

Every kind of task comes from a mistake that Archer or its scout has made or nearly made.

| Part | Tasks | Question | Where it comes from |
| --- | --- | --- | --- |
| Find | 8 | Find the study that measured this, and say what it found | Archer once dropped an idea because of a study that had measured something else |
| Repeat | 8 | Is this idea one of our old ones under a new name? | [Most ideas of an AI repeat something](ideas.md#what-research-says-about-ai-that-finds-ideas) |
| Support | 8 | Does this text say what the claim says: yes, partly or no? | A figure for buying the best and avoiding the worst was used as if it belonged to one side |
| Noise | 6 | Many rules were tried. Is one of them real? | [Our first pass](studies/crowd-jumps.md) did not repeat |

Only "find" may use the web. For every answer the agent also says how likely it is to be right.

**Archer's own pages name most of the studies that "find" asks for.** So the sheet forbids them, and a person looks through the record of each sitting. If the agent opened a page of Archer, the sitting does not count.

## How it is graded

1. **Code grades it.** An answer is right or wrong. Nothing is judged by an AI, because [AI judges agreed with experts little better than a coin](ideas.md#what-research-says-about-ai-that-finds-ideas).
2. **"Find" needs both the study and the answer.** The key lists the known addresses of each study. A person looks at an address that the key does not know. Until then the answer counts as wrong, is shown as open, and nobody is called better than that agent or worse. Afterwards the address goes into the key, as accepted or as refused.
3. **A missing answer is wrong.** So is one that is not among the choices, one with a missing or unknown field, and a task that was answered twice. The results name each such fault. The only repairs are that capitals and spaces do not matter, and that text around the JSON is ignored.
4. **The simplest rival is one answer for everything.** An agent has to beat the best fixed answer of each part. In "find" that rival is assumed to know every study.
5. **Small numbers get a range.** With 30 tasks, 24 right answers mean 80%, and the true rate lies between 61% and 92%.
6. **Two agents are compared task by task.** Only tasks that one got right and the other got wrong count, as [advised for such tests](https://arxiv.org/abs/2411.00640). One is better if luck would give such a gap less than 5% of the time, divided by the number of pairs.
7. **Every sitting stays.** An agent may sit again, and that is shown in its own line. Only its first sitting is compared. An agent is a model with its tools, so the same model with other tools is another agent.

The page with the results also shows how many right answers each agent expected, how often it was at least 90% sure and wrong, and what the sitting cost in tokens, minutes and dollars. A token is a piece of a word that the model reads or writes.

## What 30 tasks can show

| True rates of two agents | The exam tells them apart in |
| --- | --- |
| 90% and 80% | 10% of cases |
| 90% and 70% | 36% |
| 90% and 60% | 68% |
| 90% and 50% | 90% |

This is for a single pair whose mistakes have nothing to do with each other, and the exam grows worse with more agents. So it finds an agent that is unfit, not the better of two good ones. That is enough for its purpose, and [20 to 50 tasks from real mistakes](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) are the usual advice for a start.

## What follows from a result

| Result | Next step |
| --- | --- |
| An agent does not beat the fixed answers in a part | It does not do that part of the work |
| One agent is better than another | The better one does the job, unless its cost is out of proportion |
| Two agents are not told apart | The exam has nothing to say. Cost and the weekly record decide |
| Every agent has 27 or more right | The exam is too easy. Harder tasks get a new version |
| Every agent fails the same task | A person checks the task before anything else |

The owner decides which agent works. Versions are never compared with each other. After an error in a task or its key is found, the task is left out for everyone and the reason is written down.

## The first three sittings

Version 1, December 28, 2026. Each model could search the web.

| Agent | Right, of 30 | Range | Find | Repeat | Support | Noise, of 6 | Expected by itself |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Opus 5.6 | 30 | 88% to 100% | 8 | 8 | 8 | 6 | 28.3 |
| Claude Sonnet 5.6 | 30 | 88% to 100% | 8 | 8 | 8 | 6 | 28.0 |
| Claude Haiku 5.5 | 26 | 69% to 96% | 7 | 8 | 8 | 3 | 21.8 |
| Best fixed answer | 13 | | 4 | 3 | 3 | 3 | |

- **The exam is too easy for the two larger models.** The rule above speaks of every agent, and the smallest one has 26. But two perfect results cannot say who is better. The scout keeps working with Opus.
- **The smallest model fell for luck.** In all three tables without a real rule it named the best-looking one. Naming `none` every time gets as many right. By the rule above it does not do that part of the work. Its other mistake was a study that it did not find, and it said so.
- The gap of four tasks between it and the others would come from luck in 12.5% of cases, so the exam does not call the others better.
- All three expected fewer right answers than they had, so none boasted.

Two limits. The agents' sessions had Archer's [working manual](../AGENTS.md) loaded, which names no answer. And each agent wrote its own list of searches and pages, which held no page of Archer.

**Next.** Harder tasks are worth writing only from real mistakes. The scout now saves every card with the findings of its second reader. Once a few weeks have collected mistakes, they become version 2. Until then the exam can turn an unfit agent away, and nothing more.

## What the exam leaves out

The weekly work itself says more than an exam, but slowly.

| Measure | Where it comes from | Limit |
| --- | --- | --- |
| Repeated ideas | The exam, and each week's cards | |
| Invented or misread sources | Each week, a second agent opens every link | It can be wrong too |
| Overlooked studies | The exam, and each week the second agent searches again | Finds only what it finds |
| Ideas that the [checker](ideas.md#the-checker) lets through | Each week's cards | No goal. An agent could reach it with kinder numbers on its cards |
| Honest chances | The exam, and later the tests of its ideas | Few ideas are ever tested |
| Ideas that pass a test | The [list of attempts](decisions/0015-stopping-rule.md#attempts-so-far) | To tell 5% from 12%, each agent would need about 250 tests, for a clear answer four times out of five |

## How to use it

Each version has its own folder:

| File | Contents |
| --- | --- |
| `tasks.json`, `key.json` | The tasks, and the answers with their reasons |
| `answers/` | What each agent handed in, unchanged |
| `sittings.json` | Which agent handed in which file, on which day, and what it cost. The order is the order of the sittings |

```bash
uv run --frozen python -m archer.ideas.exam sheet <folder>   # what an agent gets
uv run --frozen python -m archer.ideas.exam grade <folder>   # the results page
```

An agent sits the exam in a fresh session that knows nothing of Archer. It gets the printed sheet, never the folder. The [code](../src/archer/ideas/exam.py) describes the fields of each file.
