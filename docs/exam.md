# The exam for research agents

An AI outside this repository [looks for ideas](ideas.md) every week. This exam asks how good it is at the parts of that work which have a right answer, so that two agents can be compared before one of them does the job.

It handles known information better. It finds no idea by itself, and a good result does not show that an agent's ideas earn money.

**The rules below were fixed on December 28, 2026, before any agent had sat the exam.** The tasks and their answers are in the private repository, because an agent that searches the web would find them here.

## What it asks

Every kind of task comes from a mistake that Archer or its scout has made or nearly made.

| Part | Tasks | Question | Where it comes from |
| --- | --- | --- | --- |
| Find | 8 | Find the study that measured this, and say what it found | An idea counted as unmeasured until someone found a study with 395,711 cases |
| Repeat | 8 | Is this idea one of our old ones under a new name? | [Most ideas of an AI repeat something](ideas.md#what-research-says-about-ai-that-finds-ideas) |
| Support | 8 | Does this text say what the claim says: yes, partly or no? | A figure for buying the best and avoiding the worst was used as if it belonged to one side |
| Noise | 6 | Twenty rules were tried. Is one of them real? | [Our first pass](studies/crowd-jumps.md) did not repeat |

Only "find" may use the web. For every answer the agent also says how likely it is to be right.

## How it is graded

1. **Code grades it.** An answer is right or wrong. Nothing is judged by an AI, because [AI judges agreed with experts little better than a coin](ideas.md#what-research-says-about-ai-that-finds-ideas).
2. **"Find" needs both the study and the answer.** The key lists the known addresses of each study. A person looks at an address that the key does not know, and until then the answer counts as wrong and is shown as open. After a person has looked, the address goes into the key, as accepted or as refused.
3. **A missing answer is wrong.** So is one that is not among the choices.
4. **The simplest rival is one answer for everything.** An agent has to beat the best fixed answer of each part.
5. **Small numbers get a range.** With 30 tasks, 24 right answers mean 80%, and the true rate lies between 61% and 92%.
6. **Two agents are compared task by task.** Only tasks that one got right and the other got wrong count, as [advised for such tests](https://arxiv.org/abs/2411.00640). One is better if luck would give such a gap less than 5% of the time, divided by the number of pairs.
7. **Every sitting stays.** An agent may sit again, and that is shown in its own line. Only its first sitting is compared.

The page with the results also shows how many right answers each agent expected, how often it was at least 90% sure and wrong, and what the sitting cost in words read and written, minutes and dollars.

## What 30 tasks can show

| True rates of two agents | The exam tells them apart in |
| --- | --- |
| 90% and 80% | 10% of cases |
| 90% and 70% | 36% |
| 90% and 60% | 68% |
| 90% and 50% | 90% |

This is for a single pair, and the exam grows worse with more. So it finds an agent that is unfit, not the better of two good ones. That is enough for its purpose, and [20 to 50 tasks from real mistakes](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) are the usual advice for a start.

## What follows from a result

| Result | Next step |
| --- | --- |
| An agent does not beat the fixed answers in a part | It does not do that part of the work |
| One agent is better than another | The better one does the job, unless its cost is out of proportion |
| Two agents are not told apart | The exam has nothing to say. Cost and the weekly record decide |
| Every agent has 27 or more right | The exam is too easy. Harder tasks get a new version |
| Every agent fails the same task | A person checks the task before anything else |

The owner decides which agent works. Versions are never compared with each other. After an error in a task or its key is found, the task is left out for everyone and the reason is written down.

## What the exam leaves out

The weekly work itself says more than an exam, but slowly.

| Measure | Where it comes from | Limit |
| --- | --- | --- |
| Repeated ideas | The exam, and each week's cards | |
| Invented or misread sources | Each week, a second agent opens every link | It can be wrong too |
| Overlooked studies | The exam, and each week the second agent searches again | Finds only what it finds |
| Ideas that the [checker](ideas.md#the-checker) lets through | Each week's cards | No goal. An agent could reach it with kinder numbers on its cards |
| Honest chances | The exam, and later the tests of its ideas | Few ideas are ever tested |
| Ideas that pass a test | The [list of attempts](decisions/0015-stopping-rule.md#attempts-so-far) | To tell 5% from 12%, each agent would need about 250 tests |

## How to use it

Each version has its own folder with `tasks.json`, `key.json` and one file for each sitting in `answers/`.

```bash
uv run --frozen python -m archer.ideas.exam sheet <folder>   # what an agent gets
uv run --frozen python -m archer.ideas.exam grade <folder>   # the results page
```

An agent sits the exam in a fresh session that knows nothing of Archer. It gets the printed sheet, never the folder. The [code](../src/archer/ideas/exam.py) describes the fields of each file.
