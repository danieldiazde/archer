# 0001 · Separate historical development and prospective evidence

Accepted · [Decision log](README.md)

## Context

Revised data, a universe chosen today and a model that has seen historical outcomes can all inflate a backtest. A replay alone cannot establish what a system would have decided at the time.

## Decision

Use cutoff-aware historical comparisons for development. Lock future decisions before the next open, settle only after the next observation, and stop on gaps. Handle changed overlapping bars under [0010](0010-revisions.md), which proposes to replace the original stop on any change. Keep an untouched evaluation period when possible.

## Consequences and review

Evidence accumulates slowly. Use replay for regression and behavior checks. A different execution clock needs a new cutoff and settlement contract. See [core](../core.md) and [forward tests](../../tests/test_core.py).
