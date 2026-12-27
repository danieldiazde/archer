# 0002 · Share a typed policy interface

Accepted · [Decision log](README.md)

## Context

Strategy-specific scripts and free-form model answers make outcomes difficult to compare. A single scalar target also cannot describe a basket.

## Decision

Use a frozen observation and `decide(snapshot)` through a generic policy with single-asset and portfolio specializations. Bind proposals to the observation. Distinguish zero target, abstention, invalid output and failure. Keep settlement separate.

## Consequences and review

Strict schemas catch malformed responses. Evidence references still require source and time checks. Extend the contract only when a new decision cannot be represented. See [strategy](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/src/archer/strategy.py) and [portfolio](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/src/archer/portfolio.py).
