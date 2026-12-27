# 0001 · Separate historical development and prospective evidence

Accepted · [Decision log](README.md)

## Context

Revised data, a universe chosen today and a model that has seen historical outcomes can all inflate a backtest. A replay alone cannot establish what a system would have decided at the time.

## Decision

Use cutoff-aware historical comparisons for development. Lock future decisions before the next open, settle only after the next observation, and stop on gaps. Handle changed overlapping bars under [0010](0010-revisions.md), which replaces the original stop on any change. Keep an untouched evaluation period when possible.

## Consequences and review

Evidence accumulates slowly. Use replay for regression and behavior checks. A different execution clock needs a new cutoff and settlement contract. See [core](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/core.md) and [forward tests](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/tests/test_core.py).
