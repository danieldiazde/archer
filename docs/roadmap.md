# Current state and handoff

**Reviewed December 26, 2026 (Mexico City).** Implementation baseline [#32](https://github.com/danieldiazde/archer/pull/32) plus the pieces listed under [where to resume](#where-to-resume-research). This is a dated engineering snapshot. Check the private ledger for the latest operating status.

**Where Archer stands.** The machinery runs by itself, and no idea is proven. After a company announces a late report, its stock did 3.55% worse than similar ones over three months. That holds since 2015 and [did not repeat](studies/late-filings-fair.md#result) for 2004 to 2014, so nothing is built on it, and new cases are [logged every night](forecast-log.md#late-reports). The [first season of the AI reader](studies/unseen-releases.md#result) gave no clear answer. Two other ideas failed, one did not repeat, and [small buyback offers](studies/small-offers.md#result) are too few to matter.

## Resume from a clean machine

1. Read the [vision](vision.md) and [working instructions](../AGENTS.md). Check `git status -sb`, recent merges, open work and the [change log](../CHANGELOG.md). Preserve any local changes. Follow the [setup and checks](../CONTRIBUTING.md).
2. For the next experiment, read the [core results](core.md), [research protocol](research-principles.md) and [decision index](decisions/README.md). A fresh clone has code, configuration and public findings. It does **not** contain the full research registry or paper history.
3. To continue a run, restore a trusted private backup into a separate ignored directory. Match its code revision, dependencies, data and configuration. Keep one authoritative writer. Verify the last session, pending orders and lock timestamp before invoking any command that writes. Never initialize an empty book and call it a continuation.
4. For the initial pilot, the private checkpoint is named `Archer-Core-Pilot.zip`. If available, extract its contents under a fresh `runs/core/`. Confirm that `core.sqlite` and `experiments.sqlite` exist there. With a verified copy, inspect the latest row and the study family from the repository root.

```sh
uv run --frozen python - <<'PYTHON'
import hashlib
import json
import sqlite3
from pathlib import Path

root = Path("runs/core")
if not (root / "experiments.sqlite").is_file():
    raise SystemExit("Missing study registry")
db = sqlite3.connect((root / "core.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
row = db.execute("SELECT raw, digest FROM closes ORDER BY session DESC LIMIT 1").fetchone()
if not row or hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
    raise SystemExit("Missing or damaged closing record")
record = json.loads(row[0])
for field in ("session", "next_open", "locked_at", "orders"):
    print(field, record[field])
PYTHON
uv run --frozen python -m archer.experiments runs/core history --family core_trend
```

The first checkpoint records five USD 1,000 simulated books at the December 21 close with pending December 22 orders and zero fills. It cannot establish any later activity. Use the [forward instructions](core.md) only within the next valid session window. If continuity was lost, preserve the gap and start a separately identified series. Without private state, public development and fresh replications can proceed. Disclose missing research history.

## Where to resume research

**Direction agreed December 22, 2026.** Archer should make decisions by itself in time, using statistics first and AI wherever it beats them. Volatility forecasts say how much to risk. Return forecasts, including ones drawn from news and filings, say what to own or short.

| Step | Done when |
| --- | --- |
| 1. [Forecast log](forecast-log.md) and scorer | Built. Needs a first run on live data |
| 2. Daily schedule with backup and an alert | Built in a [private repository](decisions/0014-forecast-host.md). Done after three sessions in a row without help. The outside monitor is not connected |
| 3. [All liquid US stocks](decisions/0017-stock-universe.md) | The first real [company table](company-table.md) agreed with 50 of 57 published market values. Six others were far off, and companies on the new Texas Stock Exchange were missing. The repaired version ran on December 25: 51 of the 57 agree, and six are left empty instead of wrong. The [stock score](stock-score.md) can lock its first round |
| 4. Event forecasts, rule first and AI second | The [earnings study](studies/earnings-drift.md) failed: strong reactions did not continue. The [AI reader](decisions/0016-release-reader.md) is tested first on [releases it has never seen](studies/unseen-releases.md), and reads new ones [every night](forecast-log.md#earnings-releases). [Departures](studies/ceo-departures.md) are registered and not run |
| 5. One allocator with portfolio limits | A [paper portfolio](paper-portfolio.md) of 40 stocks follows the stock score inside [fixed limits](decisions/0018-paper-portfolio.md). It is a container. A signal that passes twice gets its own version |

### New information first

Every idea is one of two kinds. The second kind keeps Archer running and honest. Only the first can earn money. A public number is not new information just because Archer had not read it before.

| Could be new information | Handles known information better |
| --- | --- |
| What a model finds in the text of [earnings releases](studies/unseen-releases.md), quarterly reports and other filings | [Forecast log](forecast-log.md), the [common test](bench.md), status page and planted bugs |
| Companies that supply a growing trend, found by reading many filings together | [Company table](company-table.md) and [stock score](stock-score.md), built from numbers everyone has |
| Quiet signs that few people follow, such as [late filing notices](studies/late-filings-fair.md) and [how much a company rewrites its report](studies/report-changes.md) | [Portfolio limits](paper-portfolio.md), costs and paper accounting |
| Deals too small for large funds, such as [small buyback offers](studies/small-offers.md) | |

None of the first kind is proven. The second kind is close to complete, so new work should come from the first column. Every new idea about stocks is judged by the [common test](bench.md), and every attempt is counted. [How Archer builds](building.md) shows the steps from an idea to a result.

**Stopping rule.** If no registered signal survives its costs in a historical test by December 31, 2027, drop the profit goal and keep Archer as a research project ([decision 0015](decisions/0015-stopping-rule.md)).

**Next, in this order.** Read the count of [rewritten reports](studies/report-changes.md) when it comes in. Read the second season of [unseen releases](studies/unseen-releases.md) in January 2027. It also decides [whether to buy at the first open](studies/unseen-first-open.md) after a release. If the count passes, let the reader look at the changed passages only, before most annual reports come out in February and March.

**Ideas looked at on December 25, 2026, without a plan yet.**

| Idea | Why it waits |
| --- | --- |
| Best ideas of patient hedge funds, from the [quarterly lists of holdings](https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets) (Form 13F) | The next candidate. Free tables since 2013. The lists are up to 45 days old when they appear, and the [evidence](https://spiral.imperial.ac.uk/entities/publication/59bae988-0303-450f-8b11-62ebe5d8cb03) ends in 2019 |
| Shortages: orders signed but not delivered that grow faster than sales | Also a candidate. [Free figures](https://data.sec.gov/api/xbrl/frames/us-gaap/RevenueRemainingPerformanceObligation/USD/CY2025Q4I.json) from 753 companies at the end of 2025. An [old study](https://www.researchgate.net/publication/253971718_Changes_in_Order_Backlog_and_Future_Returns) found a large gain from the growth of these orders. [Another one](https://business.columbia.edu/sites/default/files-efs/pubfiles/12953/Rajgopal_does_stock_mkt.pdf) found that investors overrate their size. No newer evidence was found |
| Purchases by company insiders (Form 4) | In a [study of small companies](https://arxiv.org/abs/2602.06198) from 2018 to 2024, the reaction was over after two or three sessions. A portfolio that skipped the first day had no reliable gain, and Archer cannot be that fast |
| Which company sells to which | The simple version [lost more than half its strength](https://arxiv.org/abs/2301.11394) after 2004 and was no longer reliable |
| Trades of members of Congress | [Copying them](https://ieee-dataport.org/documents/does-congress-beat-market-returns-after-46000-congressional-stock-trades-2016-2026) from the public reports trailed the index from 2016 to 2026. The House voted in December 2026 to forbid new purchases |

**After earnings.** The [crowd study](studies/crowd-jumps.md) passed: jumps without company news faded. The [same test on other companies](studies/crowd-jumps-repeat.md) did not confirm it, and a broken price spoiled its averages. [Without broken prices](studies/crowd-jumps-revision.md) it is still not confirmed, so nothing is built on it. A [nightly warning](forecast-log.md#crowd-warnings) keeps logging. [Late filing notices](studies/late-filings.md#result) would be a second reason to avoid a stock. They did worse since 2015, also in a fair comparison, but not before.

Freeze the changing-universe screener, the synthetic research benchmark and the HTML inspector meanwhile. The five core paper books are a rehearsal.

**Postponed question.** Does the five-session trend rule improve net returns against a simpler allocation at similar risk once idle cash has a realistic return? The requirements below still apply when it resumes.

- The registered 21-session trend hypothesis failed. Shorter reviews improved on slow trend after base costs. Both fully invested benchmarks exceeded the study's 20% observed drawdown budget. A later 60% basket / 40% cash comparison was exploratory. None earned promotion.
- First source a dated, attainable cash return with publication timing. Distinguish USD idle cash from the investor's outside MXN alternative. Verify the calendar, weekends, fees and currency assumptions on hand-worked examples.
- Specify a simple control, the risk measure and matching method **before** evaluation. Use only past data to size it. Do not tune exposure to reproduce a realized drawdown. Start with equal weights plus cash. Include inverse volatility as a separate challenger. Test risk parity and volatility targeting only as separately justified extensions.
- Freeze capital, eligible dates, risk tolerance, costs, minimum improvement, review date and failure rules. The [registry](experiments.md) varies one supported rule or interval per comparison. Extend and test it if a new control needs sizing parameters. No new plan has been registered for this question.
- Report all attempts, achieved risk and uncertainty. Keep the incumbent if risk differs materially or evidence is inconclusive. The original 2017–2025 window is development history. Excluding 2026 returns from that study does not certify an untouched holdout.

**Paper books.** They have no scheduled runner. Choose a persistent host and an independent health check before relying on their daily continuity. [Vendor revisions](decisions/0010-revisions.md) no longer end a series by default. Missed sessions still do. Demonstrate idempotent retries, restore from backup, a missed-session stop and one alert plus recovery per incident. [Deployment notes](operations.md) describe a proposal.

## Capability map

| Area | Working today | Remaining boundary |
| --- | --- | --- |
| [Market universe](investable.md) | 27 instruments in six fixed profiles. Six ETFs in the core study. [Dated membership replay](point-in-time.md) accepts supplied evidence. | Acquire historical membership, eligibility, changes and delisting evidence before broader equity claims. |
| [Collection](operations.md) | On-demand checks for Alpaca and Massive. Core uses Yahoo Finance separately. | Provider credentials, durable scheduling and reconciliation with corporate actions and identities. |
| [Forecasts](forecast-log.md) | Prospective log of variance and return forecasts for six ETFs, with matched scoring. [Frozen July study](forecast.md). | A live record, more assets, event forecasts and any link to position sizes. |
| [Paper accounting](architecture.md) | Single-asset reviews, basket settlement and on-demand core books. [Peso accounting](capital.md) supports alternatives and expenses. | Broker-specific fills, funding flows, calibrated costs, live risk controls and independent reconciliation. |
| [Research](experiments.md) | Registered paired historical comparisons and a [synthetic search benchmark](research-benchmark.md). | Prospective component evaluation, independent confirmation and version-transfer studies. |
| [Verification](verification.md) | Generated accounting cases, an independent settlement calculation and planted bugs, weekly and on money-code changes. | Live data, scheduling and alerts. No independent reviewer runs automatically. |
| [Inspection](operations.md) | Local HTML for recorded basket studies and feed status. | Live decision tracing, alerts and owner approval are future work. |
| Intelligence | Typed policies and deterministic controls can support future experiments. The [release reader](decisions/0016-release-reader.md) answers fixed questions, one release at a time or in batches. | The first season of its [real test](studies/unseen-releases.md#result) gave no clear answer. No LLM trader, wider news pipeline, trading memory, learned allocator or automatic promotion. |

## Earlier work worth remembering

The early mandate proposed a single-ETF HAR sizing study. The first registered allocation campaign instead used six ETFs. Keep the single-asset question open. A guarded test would hold the risk target and execution constant, compare scheduled HAR with trailing variance, and include passive and cash references. Check gaps, distributions and invalid estimates by hand before connecting the signal.

Earlier exploratory audits and synthetic pilots motivated these requirements. Their private inputs and full histories are outside this checkout. Treat them as leads to reproduce, with no claim of a validated market advantage.

| Lesson | What to test before relying on it |
| --- | --- |
| Lower forecast loss can coexist with a worse portfolio. | Attribute changes to exposure, turnover and cost. A numerical variance floor can otherwise turn a bad forecast into maximum exposure. |
| Blending more horizons or adding predicted returns can weaken a strong simple reference. | Compare risk-only sizing, direct ranking, constrained optimization and the combined book. Stress starting dates, transaction costs and simultaneous order netting. |
| A scripted scenario can reward the author's own assumptions. | Hide unseen event families. Test simple parsing, a candidate extractor and shuffled inputs separately from the mapping into returns. No external model or vendor is selected. |
| A hard cap can hide anchoring. A sparse history can make a routing rule almost never fire. | Measure decisions before and after intervention, compare independent and assisted drafts, and report how many eligible decisions had comparable evidence. |
| More information can cost more than it changes. | Include failed lookups and estimate how often information changes an action. Defer blanket labeling of rejected questions. |

## Later, in evidence order

1. Freeze a credible risk-only reference. Compare return signals and horizons individually. Test turnover, netting and portfolio-level improvements against that reference.
2. Lock independent proposals and compare optimizer feedback variants. Introduce one AI intervention at a time under a spending cap. Preserve a no-AI book. Test versioned memory, exploration and approval only when their costs and target decisions are clear.
3. Consider combined strategies after independent books can be reconciled. Compare a fixed split before adaptive allocation. Keep real execution outside this roadmap until a separate decision on evidence, operating controls and authorization.

Update this page in the same pull request that changes a capability, research priority or operating assumption. Record the date, evidence, open decision and next verifiable step. Use issues for individual tasks and [decision records](decisions/README.md) for lasting choices.
