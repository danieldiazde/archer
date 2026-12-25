# 0019 · Let a merge start the waiting jobs

Accepted · December 24, 2026 · [Decision log](README.md)

## Context

Studies and tables run in the private repository of decision [0014](0014-forecast-host.md). The owner had to start each one by hand, and again after every stop. On December 23 and 24 the study of late notices stopped twice: once at an old filing without its usual page, and once because the SEC's server timed out. Each stop cost him a visit, and mistakes with real data only showed up after a merge.

## Decision

- **A list of jobs** in the private repository says what should run once, and in which order. A change of the list that reaches the main branch starts the next waiting job. Only the owner merges.
- **It restarts itself.** Every four hours it tries again what is not finished. After five failures in a row a job is tried only once a day, and the owner gets one message.
- **A check before the merge.** Opening a pull request there first tries the new code on a few real companies. It has no access to the AI key.
- **Switches in a file.** Stock scores, nightly earnings reading and the nightly search for buyback offers are switched on or off in one file, so a merge is also the approval.

A study still runs only once. The list cannot repeat a finished one.

## Alternatives

- Start every job by hand. Full control, and the work waits for the owner.
- Let every merge run everything. Simple, but it would repeat studies and spend money without a reason.
- A rented server. See decision [0014](0014-forecast-host.md).

## Consequences and review

A merge can now spend a little money, because it can start the AI reader. The monthly limit of [decision 0016](0016-release-reader.md) holds in the code and at the provider. Review if a job ever runs that nobody expected, or if the free minutes of the host run out.
