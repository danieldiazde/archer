# 0011 · Test the tests and review by risk

Accepted · [Decision log](README.md)

## Context

Most code here is written by delegated implementers and grows faster than one person can read. The suite passed with several planted bugs, including a wrong review schedule and a drawdown check on the wrong portfolio. A passing suite alone was weak evidence.

## Alternatives

- Read every line. Thorough, and too slow to keep up.
- Rely on the existing suite. Fast, with gaps nobody can see.
- Adopt a full mutation testing tool. Broader coverage, with long runs and many harmless differences to sort through.

## Decision

Check settlement against an independent calculation on generated portfolios. Keep a short list of planted bugs and require a failing test for each. Run it weekly and when money code changes. Concentrate the owner's reading on money, risk limits and the checks themselves. Turn every escaped bug into a test and a planted bug.

## Consequences and review

The list needs maintenance when code changes, and the script stops if an entry no longer matches. Each run costs several minutes of CI time. Reconsider a mutation testing tool if escaped bugs keep falling outside the list. See [verification](../verification.md).
