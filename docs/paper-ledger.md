# Single-asset paper books

A book holds one long asset and cash. The caller owns data availability, strategy selection and the decision cutoff. This module has no broker, agent API or fund allocator.

## One session

1. Open a fresh journal with a trusted `Book` or reopen it with the same specification. Use a different file per book and one writer per file. The opening session must be an XNYS session.
2. Build the `Snapshot` from the current position and a valid forecast, then call `evaluate` and `review`. Weights are absolute integer basis points. A target of 0 sells the position. A target equal to the last closing weight rebalances after an opening gap. Abstention preserves shares unless the cap binds.
3. Lock the review before supplying the next bar. A cap violation can trigger one optional reconsideration. The caller supplies provider timeouts. An invalid revision, timeout or handled provider error leaves no discretionary order. The cap still applies.
4. For a missing signal, invalid forecast or failed initial call, explicitly lock a `Blocked` record instead. Always settle existing positions. Never use the historical scoring floor as an input to sizing. Scheduled HAR and `forecast_as_of` now raise ValueError on nonfinite or floor-level estimates. Historical batch scoring retains its loss floor.
5. Settle the immediately following XNYS session with an unadjusted `Bar`. Supply the split as new shares per old share and dividends as cash per old share, credited at the open. Cash return applies only to opening cash. Mark to the close. The next snapshot starts from this updated position.

## Check the accounting

Run `uv run --frozen pytest -q tests/test_ledger.py tests/test_strategy.py tests/test_risk.py tests/test_scheduled_har.py`.

Start with 10 shares at $100 and $9,000 cash. With a $120 open and a 100% target, a fee of 10 bp leaves $9,000 / 1.001 available for purchases. The remaining cash pays the fee. For a general target w, signed trade x, opening stock value S, opening wealth V and proportional fee rate r, the fill solves

    S + x = w × (V − r × |x|)

The cap applies to the post-fee opening allocation. The closing weight can drift. Fills assume fractional shares and idealized execution at the opening price. The simulator does not model auction timing, slippage, partial fills or liquidity.

## Replay limits

A retry of the same pending order or last settlement has no economic effect. Reopening checks the header, revalidates decisions and recomputes fills. Truncated lines, inconsistent fills and conflicting IDs fail validation. A journal cannot establish when a caller learned a price or detect coordinated edits to inputs and outputs or deletion of complete trailing events. Preserve original inputs independently. Do not use concurrent writers.
