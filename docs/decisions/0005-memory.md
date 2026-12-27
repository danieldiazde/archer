# 0005 · Separate research history from trading evidence

Accepted · [Decision log](README.md)

## Context

A recent outcome can belong to an obsolete policy. A new version can be better or worse. Pooling everything, manual scoring and discarding all prior cases each introduce distinct errors.

## Decision

Allow prior studies to inform new research. Keep their results out of trading snapshots. A future trading store must reconstruct eligible facts and matured cases at a cutoff. Keep version identity and corrections. No production vector or graph store has been selected.

## Consequences and review

Test coverage, stale evidence, version shifts, shuffled retrieval and no retrieval before choosing storage or transfer. The [synthetic benchmark](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/research-benchmark.md) exposes a trade-off between exploration and stale guidance. It cannot validate trading memory.
