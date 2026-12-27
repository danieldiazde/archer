# 0016 · Start the AI reader as a checklist, without memory

Accepted · Claude Haiku 5.5 · USD 5 a month · [Decision log](README.md)

## Context

An AI earns a place in Archer only where it beats a simple rule on the same new events ([decision 0009](0009-intelligence.md)). The first task is reading earnings releases, next to the [earnings study](../studies/earnings-drift.md).

## What the research suggests

| Source | Finding | What it means here |
| --- | --- | --- |
| [Expected Returns and Large Language Models](https://arxiv.org/pdf/2612.17923) | Fixed multiple-choice questions about earnings releases predicted later returns beyond the size of the surprise, also after the model's training date. Costs were not reported for this part | Ask fixed questions. The paper also trains weights on past releases, which version 1 does not |
| [Fast Numbers, Slow Language](https://arxiv.org/pdf/2606.29734) | Text and numeric signals did better apart than merged. Hiding the numbers hurt | Keep the reader and the rule separate. Leave numbers in the text |
| [The Memorization Problem](https://arxiv.org/pdf/2504.14765) | Models recall events from before their training date. Hiding names does not reliably stop it | Judge only on releases published after that date |
| [CHAIN](https://arxiv.org/pdf/2609.36689) | Averaging five answers instead of one helped only slightly | Ask once |
| [MemTrial](https://arxiv.org/pdf/2610.11732) and [a 2026 trading notebook](https://ceur-ws.org/Vol-4283/paper196.pdf) | Memory often added nothing, or made decisions worse. Outcomes mostly reflect the whole market | Start without memory. Later, credit a case only for its return compared with others from the same dates |

These are mostly recent working papers, read in part. They guide the design and prove nothing about Archer.

## Decision

- **Checklist.** Twelve fixed questions, each scored from −2 to 2 or left empty. The checklist score is their plain average. At least four answers are needed.
- **Direct answer.** One overall question in the same call. It is scored as a second reader, to show whether the checklist helps.
- **Quotes.** Every score needs a passage copied from the release. If the passage is not there, the score is dropped and counted. Only words and numbers are compared, because signs and spacing in tables change when copied. Version 1 also compared the signs, and dropped one answer about a table in its first real reading.
- **Untrusted text.** Text hidden from people is removed and measured. A release that speaks to a model is refused. The reader has no tools and returns only scores, so the worst result is a wrong score.
- **No old news.** A release from on or before the model's training date is refused.
- **Money.** Every call is written down first at its highest estimated cost and counts toward a limit of USD 5 per calendar month. Expect about USD 11–16 a year. Set the same limit at the provider, because a run that dies before saving cannot remember what it spent. The same release is never paid for twice. A bad reply is retried once.
- **Fair comparisons.** Every answer carries a full [description of the model](../../src/archer/reader/models.py): provider, exact name, training date, settings and output limit. That description and a fingerprint of the questions, instructions and limits form one **series**. Any change starts a new one, except a price. A saved answer is never reused across series. An answer is refused if the provider reports a different model. A test fails if the questions or instructions change without a new version.

## Alternatives

- One score for "good or bad news". Simple, and kept as the direct answer for comparison.
- An agent that trades. It mixes reading, sizing and luck, so a result explains little.
- Memory from the start. It has nothing to remember yet and would blur what helped.

## Consequences and review

Equal weights are crude. Weights may be learned later from recorded answers, as a new version. White text on a white background is not detected as hidden, though instructions in it are still refused. The attachment was found correctly in the first real filing, and reading it cost USD 0.0014.

**Old releases in batches.** Added on December 24, 2026. The model was trained on data up to June 30, 2026, so releases published later are an [honest test](../studies/unseen-releases.md) although their outcome is known. They are read through the provider's batch service at half the price. The questions, settings and series are the same as every night. The monthly limit stays at USD 5 and is divided in advance between that study and the nightly reading. Money is reserved at its highest cost before a batch is sent. The first batch holds 25 releases, and nothing more is sent while fewer than 90% of the finished requests have a readable reply. If nobody can tell whether a send arrived, the money stays counted until the provider's list of batches shows it. Only a case that the list cannot settle waits for a person.

The first real season will be a trial of the machinery as much as of the idea. Add memory only as a rival version, next to one given random cases.

**Checking the model.** The provider [states](https://platform.claude.com/docs/en/about-claude/models/model-ids-and-versions) that a model name always means the same weights, and that updates get a new name. Its serving software can still change. So the check is small:

| When | What |
| --- | --- |
| Every call | The provider must report the requested model |
| Once, after the first ten releases | Read them five times each. This measures how much answers vary by themselves |
| Once a quarter | Read the same ten again. Raise an alert if they moved more than that variation explains, with about a 0.2% chance of a false alarm |

After a real change, raise `revision` in the model description. That starts a new series and a new baseline. A weekly check would cost little and add nothing, because results are judged by season. The model will not be retired before October 7, 2027. Choose its successor before the July season ends, and run both on the same releases for one season.
