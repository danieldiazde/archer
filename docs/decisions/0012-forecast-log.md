# 0012 · Record every idea as a forecast before the outcome

Accepted · [Decision log](README.md)

## Context

Archer had no place to compare a quantitative arm with an AI arm. The paper books hold five fixed rules, stop for good after one missed session and cannot accept a new rule. Portfolio returns also take many years to separate two good ideas.

## Alternatives

- Extend the paper books. That keeps their fragility and tests ideas on their noisiest outcome.
- Let an AI arm trade directly. It would mix judgment, sizing and luck in one number.
- Score only volatility. That measures risk and never says what to own.

## Decision

Keep an append-only log of versioned forecasts for two targets, variance and return. Treat sessions as independent rows, so a gap stays a gap. Lock answers between the close and the next open. Measure returns from the next open. Compare arms on matched questions and test across sessions. Turn forecasts into positions later, in one separate allocator.

## Consequences and review

Any number of arms and versions can run together, and an AI arm needs no special path. Return forecasts are very noisy, so many will stay inconclusive. The current paper series becomes a rehearsal. Reconsider the return definition if Archer ever trades during the day. See the [forecast log](../forecast-log.md).
