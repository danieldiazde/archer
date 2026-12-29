# 0014 · Run the daily forecasts from a private repository

Accepted · [Decision log](README.md)

## Context

The [forecast log](../forecast-log.md) is useful only if it runs every session. A laptop can be closed. The results contain vendor prices and unpublished forecasts, and this repository is public.

## Alternatives

- A rented server. It starts on time, costs money, and needs maintenance and a separate backup.
- A cloud scheduler with storage. Reliable, with more accounts, permissions and billing to manage.
- The owner's computer. Free, and it misses days.

## Decision

Use a scheduled GitHub Actions workflow in the private `archer-runs` repository. Try five times between the close and the next open. Pin the exact Archer commit. Store rows as append-only text and rebuild the database from it on every run, which tests recovery daily. Open an issue when the last try is incomplete or any try crashes. An outside monitor is optional until the owner connects one.

## Consequences and review

GitHub can start a schedule late or skip it, and it cannot report a run that never started. Each push adds a timestamp outside the owner's computer. Move to a small server if a session is missed despite five tries, or if Yahoo Finance rejects GitHub's servers. Review after the first ten sessions. Studies and tables run in the same place, and [a merge starts them](0019-waiting-jobs.md). Since December 29, 2026, a [trial at AWS](0021-aws-trial.md) runs next to it.
