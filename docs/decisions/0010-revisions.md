# 0010 · Log small vendor revisions and review material ones

Accepted · [Decision log](README.md)

## Context

The forward runner stopped on any difference in 252 overlapping sessions. A one-cent correction, or a change in the last digits of a number, ended the series with no way to continue. Accepting every change silently would hide bad data and could misstate cash or shares.

## Alternatives

- Stop on any change. Safe, and too fragile for months of daily records.
- Always use the newest history. Continuous, with no visible record of what changed.
- Keep the first recorded history forever. Stable, while known errors stay in later signals.

## Decision

Ignore representation noise. Log price changes up to 10 basis points of the recorded close and continue. Hold larger price changes and every distribution change until the owner accepts those exact values. Never accept a rescaled history, because a split changes the shares held. Keep earlier decisions, fills and balances unchanged. Pay a late distribution on the shares held going into its date.

## Consequences and review

Small errors can enter signals without review, although each is recorded. Many small changes in one download do not trigger review. The 10 basis point limit is a judgment with no measured revision history behind it. Revisit it after 60 sessions using the logged revisions. A held revision still has to be resolved before the next open. Missed sessions remain unrecoverable. See [core](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/core.md) and [tests](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/tests/test_core.py).
