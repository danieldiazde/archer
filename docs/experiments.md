# Registered historical experiments

One study compares two deterministic basket rules over the same dates. Register before running it. Each family collects related attempts, including failed runs. A comparison can show how much a change would have earned in this sample. The registry cannot certify that the researcher has never seen the data.

## Try the example

These two synthetic assets illustrate a cost reversal. Create a local directory with `mkdir -p runs/demo` and save the following as `runs/demo/panel.csv`.

```csv
asset,session,open,close,split,dividend_per_old_share,cash_return_bp
A,2025-01-02,100,100,1,0,0
B,2025-01-02,100,100,1,0,0
A,2025-01-03,100,120,1,0,0
B,2025-01-03,100,100,1,0,0
A,2025-01-06,120,119.82,1,0,0
B,2025-01-06,100,100,1,0,0
```

Save the following as `runs/demo/plan.json`. Only the review interval changes. The MXN 100 bill is an illustrative incremental cost for the candidate. It affects the account comparisons only.

```json
{
  "experiment": "daily_01",
  "family": "rebalance_interval",
  "informed_by": [],
  "hypothesis": "Restoring equal weights daily improves return over five-session reviews after trading costs.",
  "source": "Synthetic two-asset example",
  "first_fill": "2025-01-03",
  "last_mark": "2025-01-06",
  "control": {"rule": "equal", "interval": 5},
  "candidate": {"rule": "equal", "interval": 1},
  "cost_bp": 10,
  "stress_bp": 30,
  "hurdle_bp": 0,
  "drawdown_budget_pct": 20,
  "account": {
    "initial_mxn": 20000,
    "fx_fee_bp": 0,
    "benchmark": {"kind": "scenario", "mxn_per_usd": 20, "annual_effective_pct": 7},
    "expenses": [{"session": "2025-01-03", "book": "candidate", "amount_mxn": 100}]
  },
  "other_sizes_mxn": [100000]
}
```

From the repository root, use a single persistent registry for related research.

    uv run --frozen python -m archer.experiments runs/lab register runs/demo/plan.json runs/demo/panel.csv
    uv run --frozen python -m archer.experiments runs/lab run daily_01
    uv run --frozen python -m archer.experiments runs/lab history --family rebalance_interval

Registration prints a receipt. The runner reads the stored plan and exact CSV bytes. No source file is needed after registration. Detailed reports and journals live under `runs/lab/runs/daily_01/`. Keep the database, market data and account assumptions private.

## What to compare

The **primary metric** is the difference in cumulative USD return between candidate and control after the registered proportional cost per traded leg. One basis point (bp) is 0.01 percentage points. The measurement covers the specified window without annualization. Each simulation uses fresh rule instances. The normalized runs use USD 10,000, fractional fills and no fixed expenses.

| View | Question | Example candidate advantage |
| --- | --- | ---: |
| Frictionless | Did the allocation change help before costs? | +0.75 bp |
| Net, 10 bp per leg | Did the benefit cover trading? | −0.25 bp |
| Stress, 30 bp per leg | How sensitive was the result to cost? | −2.24 bp |
| MXN 20,000, including the bill | What would the smaller account retain? | −50.25 bp |
| MXN 100,000, including the bill | How much does scale change that answer? | −10.25 bp |

These five views count as one attempt. The candidate sold a little of A after its rise. The following decline was small enough that the cost of selling A and buying B exceeded the gain from rebalancing. Two sessions illustrate arithmetic only.

The primary gap must strictly exceed the registered hurdle. The separate drawdown check compares the candidate's observed net USD drawdown to the budget. This is a diagnostic. It cannot enforce a future loss ceiling. Check the [MXN account](capital.md) drawdowns, outside alternatives and stressed results separately. No test here establishes statistical significance or automatically promotes a policy.

Both account sizes follow their own compounded wealth paths. The same fixed bills apply to each. The current ledger has no deposits or withdrawals. To compare strategies across future external flows, value just before and after each flow and geometrically link the flow-free interval returns. Model minimum commissions, whole shares, liquidity and market impact before assuming percentage performance scales to a different execution environment.

## How research memory works

1. Inspect the entire family before designing a revision. Registrations store the hypothesis, sources, inputs, method fingerprint, primary comparison, costs, dates, hurdle and budget. Each receives a family attempt number. Any earlier registered window sharing evaluation dates appears in `overlapping_windows`, even across families. Overlap is a warning. Different dates alone cannot establish independence.
2. For a revision, choose a new ID, retain the family and cite the earlier completed or failed studies that shaped it in `informed_by`. A pending study cannot be cited as evidence. Use the [basket CSV format](baskets.md) with sufficient warm-up. Choose `equal`, `inverse_vol`, `top_two` or [`trend_cash`](core.md). Change exactly one of rule and interval. Freeze the final mark by ending the CSV there.
3. Reconstruct the evidence available before a specific registration with `history --before daily_02`. Event order fixes the cutoff. A result that arrived after registration remains invisible in that view, even if its study started earlier. The example ID requires a second registration.
4. Keep **research memory** separate from **trading memory**. Only the frozen rule and market snapshot enter a decision. A future researcher can cite this study to propose a new test. Its historical outcomes are never supplied as similar live trade cases. A later memory experiment should pin model, prompt, tools, retrieval version and eligible case IDs. Record what was retrieved before each trade, then release outcomes only after the horizon and data availability cutoff. Compare against an otherwise identical memory-disabled control on future observations.

SQLite commits the start before simulation. A failed run remains in history. An interrupted one remains running and cannot silently restart. Restore the registered Python environment and source before starting an unrun plan. The local hash chain detects accidental edits and links successive registrations and outcomes. It cannot prove wall-clock priority or prevent an owner from replacing the database. Preserve receipts independently for stronger verification. Family counts cover only this registry. They do not implement multiple-testing correction.
