# How Archer decides whether a change is worthwhile

The investor cares about ending wealth after all costs and the risk taken to get there. Researchers also need to know which change caused an improvement. Answer those questions separately. A cheaper rejection can be valuable research even if it never changes a position.

## Ask the right comparison

| Decision | Preserve this comparison |
| --- | --- |
| Was capital worth committing? | Same starting capital and dates against cash, an investable passive portfolio and the outside account in the investor's currency. |
| Did the system improve? | New whole portfolio against the frozen incumbent. Record which positions fund the change. Charge trading costs on actual net orders within each book. |
| Did a model improve a decision? | Identical execution and limits with the strongest affordable simpler method. Hold other components fixed. |
| Did AI add value? | Hybrid against a competent frozen quant system. Give the control the same new information where possible. Disable one capability at a time. |
| Did human approval or a risk intervention help? | Keep separate self-financing books. Also compare raw, revised and constrained proposals on matched snapshots for diagnosis. Never route a forbidden target. |

Keep the original control throughout a trial. Improve the quantitative reference **between** rounds. Report performance against both old and new references when changing them.

## Review a feature before funding it

Copy these questions into a proposal or issue. Keep private economics out of public threads.

1. **Mechanism.** Which decision changes, how often and why? What finding would contradict the idea? Identify the cheapest credible alternative, including doing nothing.
2. **Economics.** Name the currency, capital range, horizon, funding source and acceptable risk. Estimate data, inference, infrastructure, engineering, turnover, latency and failure costs. Distinguish pilot spending from recurring bills.
3. **Break-even.** For one year, let `C` be starting capital, `d` the incremental net return after variable costs and `F` additional fixed costs including remaining build cost for that year. Approximate incremental value by `C × d − F`. The break-even improvement is `F / C`. An illustrative annual 120 expense on 10,000 requires 1.2 percentage points. Do not charge the same expense twice. Use the ledger for dated cash flows and compounding.
4. **Uncertainty.** Give adverse, neutral and favorable cases. Label measured inputs and assumptions. Use probabilities only with a defensible basis. Stress reliability, missed opportunities and costs. If the pilot can change a decision, estimate the value of that information versus its cost. Otherwise state the independent research benefit and cap its budget.
5. **Evidence.** Pin the incumbent, candidate, hypothesis, data cutoff, dates, execution, costs, primary metric, minimum worthwhile change, risk checks, failure handling and review point. Identify the evidence needed to distinguish a useful effect from noise.
6. **Decision.** Choose archive, bounded research, prospective paper pilot, keep incumbent or adopt into a paper portfolio. Name an owner and rollback condition. A forecast, behavioral score or profitable backtest cannot by itself authorize adoption.

Use explicit hurdles and separate constraints. Combining cost, reliability, risk and profit into a single weighted score can conceal a failure.

## Measure at three levels

- **Registered historical comparison.** The [registry](experiments.md) currently uses the candidate minus control cumulative USD return after proportional costs, in basis points. It checks observed drawdown separately. Show gross, net and stressed results. Daily paired observations include no-trade days. Use a common risk budget and report achieved risk. A 20% study budget is neither a stop order nor a promised loss ceiling.
- **Account.** Use [peso accounting](capital.md) for different account sizes, actual conversion assumptions, dated outside alternatives and fixed bills. Distinguish cash inside the portfolio from money kept elsewhere. Flag unmodeled taxes, minimum commissions, liquidity and other material gaps. Capital flows require additional handling before comparing live results.
- **Diagnostics.** Report compounded growth, volatility, drawdown, tail losses, turnover, exposures, operating failures and spend. The early mandate considered annual certainty-equivalent return, `mean − λ × variance / 2` with annualized inputs. If used, freeze risk aversion first and subtract each book's own score. This preference can hide different loss paths. It did not replace the registered primary measure.

## Evidence rules

- **Protect time.** Reconstruct only evidence available at each decision, including release times, corrections, membership and fully observed labels. Use walk-forward historical research for quantitative development. Keep a separate record of inspected periods. Replaying an LLM on old headlines tests behavior. Its prior exposure to future events can contaminate a return claim. Lock new decisions prospectively.
- **Protect the denominator.** Record withdrawals from the experiment, timeouts, rejected drafts, abstentions, invalid outputs, outages and costs. Specify a fallback in advance. A one-step counterfactual cannot reproduce later holdings after portfolios diverge.
- **Protect the comparison.** Register before scoring, keep failures and link revisions through `informed_by`. Identify overlapping observations and all variants tried. Avoid treating repeated model calls as independent market days. Plan paired uncertainty estimates that respect dependence, sensitivity checks and confirmation on fresh evidence. These are review responsibilities beyond what the registry automates.
- **Protect the outcome.** Publish results with their period, assumptions and limitations. Label exploratory follow-ups. Stop on leakage, broken accounting or limit breaches. Preserve inconclusive results. A newer version earns no presumption of superiority.

## What memory can learn

**Research memory** links a hypothesis, relevant prior attempts, code, costs, evidence, decision and open questions. The [registry](experiments.md) keeps local history. Summarize material findings in reviewed documentation so a fresh checkout can recover the reasoning. Negative results belong there too.

**Trading memory** remains a proposed experiment. Record immutable facts, source, event time, availability, revisions, strategy and model versions, retrieved IDs and drafted action. Release outcomes only once the horizon has elapsed and the data is available. Keep factual corrections separate from judgments. Never allow an agent's retrospective assessment to overwrite an observed outcome.

Start with structured, time-filtered retrieval. Compare vector similarity for text and graph links for provenance only when a measured limitation justifies them. Test stale, shuffled and disabled memory. Comparisons across versions should include isolation, recency weighting and controlled transfer. A step change can invalidate old feedback, while a reset can leave too few cases. Report coverage and missing comparable decisions. Neither recency nor an agent's self-rating resolves this trade-off.

**Exploration** belongs in a separate budget. Preserve an independent draft, request disconfirming evidence before commitment and log the cost of unanswered questions. Evaluate a sampled subset of rejected alternatives only if the learning could justify the cost. Use seeded, balanced cases, unseen tests and a separate evaluator. Measure future decision quality with feedback removed. See the [synthetic benchmark](research-benchmark.md) for where stale evidence can mislead search.
