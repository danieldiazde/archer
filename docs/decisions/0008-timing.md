# 0008 · Keep the investment clocks independent

Accepted · [Decision log](README.md)

## Context

A 21-session forecast or refit interval does not tell us when to trade. A strict weekly schedule also rules out potentially useful responses between reviews.

## Decision

Separate observation availability, forecast horizon, parameter fitting, review, execution and exit. The core study compares 21, five and one-session reviews with a common 252-session signal and next-open fills. Preserve holds and drift between reviews.

## Consequences and review

Daily trend led before fees. Five-session trend led at the base cost. Neither proves a universal schedule. Test timing again when costs, signals or investability change. See [core results](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/core.md).
