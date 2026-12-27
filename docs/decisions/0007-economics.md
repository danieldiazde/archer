# 0007 · Separate portfolio returns from account economics

Accepted · [Decision log](README.md)

## Context

A percentage comparison can hide the burden of fixed subscriptions. Testing only one balance can hide a useful strategy at another scale. Zero trading costs can change the winner.

## Decision

Use net normalized return differences as the registered primary metric with a separate drawdown check. Run account scenarios with FX, outside alternatives and fixed bills. Keep the earlier risk-adjusted preference as a diagnostic.

## Consequences and review

Account size, cash rates and expenses can reverse a decision. Extend the settlement model before claiming results under whole-share restrictions, external flows or variable impact. See [capital](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/capital.md) and [feature review](../research-principles.md).
