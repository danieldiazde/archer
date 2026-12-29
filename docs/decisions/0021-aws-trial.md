# 0021 · Try the nights at AWS

Accepted for a trial · December 29, 2026 · [Decision log](README.md)

## Context

Decision [0014](0014-forecast-host.md) put the nightly work on GitHub, because it is free and needs no server. After four market days no forecast has missed its deadline. But the margin is thin:

- **It starts late.** On the night of December 28 the log of late reports was planned for 04:41 UTC and saved at 13:03. New listings were planned for 05:41 and saved at 14:00. The market opens at 14:30, and what comes later does not count. GitHub [does not promise a time](https://docs.github.com/en/actions/using-workflows/events-that-trigger-workflows#schedule).
- **It may not be allowed.** GitHub's machines are for work on [the software project of the repository](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features). Nightly market research is a grey area. Decision 0014 did not mention this.
- **Long tests do not fit well.** They are cut into pieces, and saved market data disappears after a week without use.

The free minutes are not the reason. In December about 900 of 2,000 were used.

## Alternatives

- **A clock outside GitHub** that starts its workflows on time. Free, but the second and third point stay.
- **A rented server that is always on.** About €7 a month at OVH, $44 to $48 at the large providers for the same 8 GB. Somebody has to update it.
- **Vercel.** Made for websites. A job may run 5 minutes with 2 GB on the free plan, and our tests need hours and about 4.5 GB.

## Decision

Try AWS Fargate next to GitHub. A machine exists only while a task runs and is paid by the second, which should be about $3 a month for the nights. One file describes the whole setup, so it can be read, changed in a pull request and deleted in one step.

1. **Probe.** A machine at AWS asks whether Yahoo and the SEC answer it. If Yahoo refuses, the trial ends.
2. **Trial.** Five market days next to GitHub. AWS writes to its own branch, never to `main`, and opens no issues. The AI reader stays on GitHub, or every release would be paid twice.
3. **Compare.** Every planned run has to start less than five minutes late, and the forecasts have to be the same where both saw the same prices.

GitHub keeps the code, the checks of pull requests and a copy of every result, whatever comes out.

## Consequences and review

There is a second account to look after, and a key that ends after 90 days. A mistake can cost money, so messages come at $5 and $10. The Free plan of a new account ends after six months at the latest. The owner decides after the comparison. A move needs a new record, which then replaces 0014.
