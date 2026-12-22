# What Archer should become

**Purpose.** Grow an individual investor's long-term compounded wealth after costs, at explicit and affordable risk. Compare the outcome with both a practical passive portfolio and leaving the money elsewhere. A profitable year can still disappoint on either comparison. One good year also leaves considerable uncertainty about skill.

**Architecture.** Build a reusable quantitative research platform. A small account makes fixed costs consequential. Favor liquid instruments, realistic trading horizons, reproducible experiments and simple operations. Maintain a strong, improving quantitative reference even if AI never earns an allocation.

**Ambition.** Over time, Archer should identify gaps in its own decisions, propose falsifiable explanations, prioritize experiments under a budget and recommend improvements. Give it progressively more autonomy only after measuring reliability and economic value. The owner retains authority over risk, spending, promotion and any future change to real-money permissions.

The [roadmap](roadmap.md) distinguishes current capabilities from these goals. Update this page when the mandate changes. Preserve the rationale in a [decision record](decisions/README.md).

## An investment decision

1. Freeze the information available at decision time. Include prices, holdings, investability, corporate actions and, when justified, timestamped external evidence. Track when Archer could actually use each fact.
2. Let strategies propose targets or abstain through the same typed interface. Compare signals across horizons. A forecast horizon, model refit, decision review and execution are separate choices. Allow an explicit decision to do nothing.
3. Produce one funded portfolio. Attribute each strategy's contribution, combine overlapping exposure, net compatible orders and reserve cash. Recheck risk on combined holdings. A proposed strategy must say what funds it and improve the whole portfolio.
4. Apply deterministic limits. Retain the original draft, feedback, revision, final target and reasons. A profitable rejected proposal is evidence for reviewing the policy later. It cannot override today's hard limit.
5. Account for actual simulated fills, dividends, drift, cash, conversion costs, failures and overhead. Compare independent books continuously. Keep the alternative that was rejected visible as a separate counterfactual.
6. Explain the current decision stage, inputs, uncertainty, alternatives, risk changes and costs. Eventually send routine summaries and urgent failure or recovery notices. An inspector should let the owner reconstruct a decision from its evidence.

## Where returns might come from

Volatility measures risk. It does not say what to own. Archer should search for specific opportunities as well, such as a leadership change, an index addition, a cluster of disclosed insider or congressional trades, or a policy change that raises demand for one industry. Use only public information, dated by when it became available.

Test each kind of event twice. First use a fixed rule on dated events, then an AI judgment on the same events. AI earns its place where reading and reasoning beat the rule. Much of a well-known event is in the price by the next open, so measure what remains after that.

## Where intelligence might earn its cost

| Question | Comparison worth running |
| --- | --- |
| Can external information improve decisions? | Compare structured event extraction with a simple parser on identical time-stamped news and filings. Test understanding, prior market expectations, return mapping and allocation separately. |
| Can the optimizer teach a model? | Lock independent quant and agent drafts. Compare a second attempt alone, diagnostics only, and seeing the recommendation. Remove feedback on fresh cases to test transfer and anchoring. Keep independent books alongside the hybrid. |
| Do agents show human-like biases? | Randomize anchors, framing, recent wins and order of evidence on matched cases. Measure responses before and after caps, calibration, consistency and error. A model that always abstains can look perfectly stable. |
| Does historical memory help? | Compare no memory, structured retrieval, semantic search and graph relationships on the same eligible history. Include shuffled and stale controls. Test cross-version transfer separately. |
| Does human approval help? | Run automatic and approval-only paper books with matched starting conditions. Record reasons, deadlines and missing responses. Track divergent holdings and review costs. |
| Can a researcher choose better experiments? | Compare budgeted search, exploration and independent confirmation. Reward decisions that improve subsequent outcomes, including keeping the incumbent. Charge unsuccessful probes too. |

A future agent should use bounded tools over a frozen snapshot, return typed proposals and have no trading credentials. Treat external text as untrusted. Test injection resistance offline. Search for disconfirming evidence before settling on a thesis. Explore alternatives in shadow books under a capped budget. Price extra lookups, rejected-question labels and repeated samples before adding them.

## Boundaries

Current scope is long-only, unlevered paper research. High-frequency execution is outside the mandate. Crypto, derivatives and live routing are deferred. A future private portfolio could restrict proposals to a small sleeve under human review. Keep holdings, approvals, provider data and credentials private. Publish only reproducible methods and results cleared for sharing.

A failed hypothesis can save money and improve future research. Track that learning separately from returns. Better code, more context and newer models each need evidence before we claim better investment decisions.
