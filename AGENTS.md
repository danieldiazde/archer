# Working on Archer

This file is the shared operating manual. [CLAUDE.md](CLAUDE.md) imports it. Keep shared rules here and import them from tool-specific files. Write repository content in English.

## Start here

Check `git status -sb`, recent changes, the [handoff](docs/roadmap.md), [vision](docs/vision.md) and relevant [decisions](docs/decisions/README.md). Preserve unrelated work. Identify the requested outcome, affected state and verification plan.

Before building anything, ask: **does this give Archer new information, or only handle the same information better?** Archer needs some of the second kind to run and to measure. Only the first can lead to profit. New means not yet in the price, and not merely new to Archer. Say which kind a change is, and [prefer the first](docs/roadmap.md#new-information-first). Then follow the steps in [How Archer builds](docs/building.md).

The owner delegates implementation and wants to learn engineering judgment. Explain consequential choices, alternatives and failure modes in plain language. Discuss material changes of direction before committing to them. Handle routine details autonomously. For discussion-only requests, leave the checkout and run state unchanged.

## Where to look

| Task | Start with |
| --- | --- |
| Trace an investment decision | [Architecture](docs/architecture.md) and [core runner](src/archer/core.py) |
| Evaluate a feature or its cost | [Research principles](docs/research-principles.md) |
| Register a comparison or inspect prior attempts | [Experiment guide](docs/experiments.md), [registry](src/archer/experiments/__init__.py) and [scoring](src/archer/experiments/study.py) |
| Test research policies on synthetic cases | [Benchmark](docs/research-benchmark.md) |
| Change what is known about a company | [Company table](docs/company-table.md), its [dated figures](src/archer/companies/facts.py) and [build](src/archer/companies/table.py) |
| Score stocks or follow their results | [Stock score](docs/stock-score.md), its [formula](src/archer/companies/score.py) and [record](src/archer/forecasts/stocks.py) |
| Check market eligibility and timing | [Fixed profiles](docs/investable.md), [dated membership](docs/point-in-time.md), [daily inputs](src/archer/data/daily.py) and [sessions](src/archer/sessions.py) |
| Add or change a forecast | [Forecast log](docs/forecast-log.md), its [arms](src/archer/forecasts/arms.py) and the [log of late reports](src/archer/forecasts/late.py). The [July study](docs/forecast.md) is frozen |
| Study what prices do after dated news | [Earnings](docs/studies/earnings-drift.md), [crowd](docs/studies/crowd-jumps.md), [crowd repeat](docs/studies/crowd-jumps-repeat.md), [crowd revision](docs/studies/crowd-jumps-revision.md), [late filing](docs/studies/late-filings.md), its [fair repeat](docs/studies/late-filings-fair.md), [unseen release](docs/studies/unseen-releases.md), [first open](docs/studies/unseen-first-open.md), [small offer](docs/studies/small-offers.md), [rewritten report](docs/studies/report-changes.md) and [departure](docs/studies/ceo-departures.md) plans, and the [filing reader](src/archer/events/edgar.py) |
| Look for ideas in what nobody expected | [The month's surprises](docs/company-table.md#the-months-surprises) and its [code](src/archer/companies/surprises.py) |
| Judge a new idea about stocks | [Plan template](docs/studies/template.md), [common test](docs/bench.md) and its [code](src/archer/events/bench.py). Add a row to [decision 0015](docs/decisions/0015-stopping-rule.md) before it runs |
| Change what the AI reads, asks or may spend | [Reader design](docs/decisions/0016-release-reader.md), [checklist](src/archer/reader/earnings.py), [paid calls](src/archer/reader/calls.py) and [batches](src/archer/reader/errand.py) |
| Change the paper stock portfolio | [Its rules](docs/paper-portfolio.md), [limits](docs/decisions/0018-paper-portfolio.md) and [code](src/archer/forecasts/holdings.py) |
| Add a strategy or allocation | [Typed policy](src/archer/strategy.py) and [allocation rules](src/archer/allocation.py) |
| Review a single-asset cap or fill | [Risk review](src/archer/risk.py) and [paper ledger](docs/paper-ledger.md) |
| Check multi-asset budgets, fills or returns | [Settlement](src/archer/portfolio.py), [basket simulator](src/archer/baskets.py) and [accounting assumptions](docs/baskets.md) |
| Compare FX, expenses and outside alternatives | [Peso accounting](docs/capital.md) and [implementation](src/archer/capital.py) |
| Check feed health or resume a paper book | [Collection](docs/operations.md) for feeds, [core guide](docs/core.md) and [handoff](docs/roadmap.md) for books |
| Check whether the tests would catch a bug, or handle one that escaped | [Verification](docs/verification.md) and [planted bugs](scripts/planted_bugs.py) |
| Prepare a change | [Contribution checks](CONTRIBUTING.md), [PR template](.github/pull_request_template.md) and [change log](CHANGELOG.md) |

## Operating modes

Choose the mode from the requested action. A task can span modes when its scope covers each step. These rules guide work and grant no credentials or runtime privileges.

| Mode | Permitted work | Boundary |
| --- | --- | --- |
| Research | Inspect evidence, compare alternatives and design tests. | Keep active books and registrations unchanged. Inspect registry history on a verified copy because `history` can initialize a missing database. |
| Development | Edit code and docs, test in isolated directories and prepare a PR. | Use fixtures for verification. A merge neither advances a book nor promotes a strategy. |
| Experimentation | Register and run scoped studies within the agreed budget. | Verify the intended registry and prior attempts first. Freeze inputs, control, costs, dates and evaluation criteria before scoring. Preserve frozen studies and failures. Link revisions under new IDs. |
| Operations | Inspect receipts, freshness and pending decisions. | Treat collection, `forward` and the forecast log as writes. Only run them for an authorized source or book after checking the root, session and last committed state. Keep one writer. |
| Live trading | Disabled. | Never submit brokerage orders or handle trading keys. |

Keep credentials, holdings, employer material and licensed feeds out of Git and public reports. Private run state stays out of this public repository. The scheduled forecast log lives in the private `archer-runs` repository ([decision 0014](docs/decisions/0014-forecast-host.md)). New spending, hosting, scheduling, risk policy changes and promotion require an explicit owner decision.

## Protect the evidence

- Trace each number to its run, dates, inputs, currency, costs and comparator. Use the registered metric and shared ledger. Report missing evidence and label scenarios or exploratory follow-ups. Keep synthetic, historical and prospective results separate.
- Preserve the typed proposal, enforced constraints and settlement separately. Distinguish abstention, an explicit zero target and failure. Never size from future information, missing inputs or a variance floor used for scoring.

## If something fails

| Condition | Response |
| --- | --- |
| Transient timeout or partial feed | Check the receipt first. Retry only a safe, repeatable action within its budget and deadline. Preserve the source and cutoff. |
| Uncertain write or interrupted trial | Inspect committed state before acting. Never reset a running experiment, duplicate a fill or overwrite a receipt. |
| Stale or revised inputs, failed digest, leakage, broken accounting or risk breach | Stop the affected decision or analysis. Preserve evidence, report the last valid state and reconcile before resuming. Continue independent checks safely. The core paper series may continue after logging a price revision within the limit in [decision 0010](docs/decisions/0010-revisions.md). |
| Missed decision window | Preserve the gap. Never backdate a decision. Start a separately identified series if continuity is lost. |

## Repository health

- Prefer clear names and small functions. Comment only to explain a non-obvious reason, invariant or hazard, such as why a label is unavailable at a cutoff. Remove stale comments, narration, commented-out code and temporary debugging. Keep useful public contracts and research assumptions documented.
- Reuse existing paths. Remove code, imports, dependencies, flags and fixtures made obsolete by this change. Check callers, tests and reproducibility first. Preserve frozen studies, evidence and unrelated work. Avoid speculative abstractions and broad cleanup in a focused PR.
- Use one short-lived branch and one open PR per change. Reuse them for follow-ups while open. After merge, follow the [branch cleanup rules](CONTRIBUTING.md). Keep active work intact and report leftovers.

## Finish the handoff

Add regression coverage for changed behavior. For money code, run the [planted bugs](docs/verification.md) and add one for each bug that escaped. Follow the [checks and documentation update rules](CONTRIBUTING.md). Inspect the staged diff, confirm the exact head and passing CI before merging, then verify the result on main. Report results, limitations and the next verifiable step.

**No self-attribution.** Use neutral branch names. Never add an assistant or tool as an author, contributor, co-author, signer, reviewer or generator in commits, trailers, pull requests, code, documents or artifacts. Verify the configured identity and outgoing metadata. If an automatic signature or identity would violate this, use an authorized clean path or stop before publishing. Never impersonate anyone or remove legitimate human credit. Experimental model identifiers belong in research provenance when required.
