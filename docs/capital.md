# Was the account worth funding?

Start every alternative with the same number of pesos on the same date. Compare a USD paper strategy with both a passive position and the money left outside the broker. The broker's cash book stays in USD and receives the cash return supplied in each bar. It can gain or lose pesos even when its dollar balance stays flat.

## A reproducible example

    uv run --frozen pytest -q tests/test_capital.py::test_profitable_year_can_trail_both_alternatives

The test uses synthetic prices from January 2, 2025 through January 2, 2026. Two books buy the same asset once. Its price rises 10%. Each pays 10 basis points on purchase and 20 basis points per currency conversion with flat FX. One pays an additional MXN 600 operating bill. The outside account earns an illustrative 7% effective annual rate.

| Alternative | Ending MXN | Profit MXN | Difference vs outside MXN |
| --- | ---: | ---: | ---: |
| Outside account | 21,400.00 | 1,400.00 | 0.00 |
| Buy and hold | 21,890.20 | 1,890.20 | 490.20 |
| Same trades with overhead | 21,290.20 | 1,290.20 | −109.80 |

The paid book earned money and finished behind both alternatives. These comparisons measure outcomes. They cannot establish skill or select a feature for deployment.

## Running a comparison

Save the following hypothetical inputs under an ignored path such as `runs/account.json`. Use a fresh output directory and the [basket panel format](baskets.md).

```json
{
  "initial_mxn": 20000,
  "fx_fee_bp": 20,
  "benchmark": {
    "kind": "scenario",
    "mxn_per_usd": 20,
    "annual_effective_pct": 7
  }
}
```

    uv run --frozen python -m archer.baskets panel.csv runs/example --first-fill 2025-01-03 --mxn-account runs/account.json

The same option works in `archer.compare` and `archer.investable --compare PROFILE`. Supply either `--capital` in USD or `--mxn-account`. The USD default remains 100,000. In Python, pass `capital=MxnAccount.read("runs/account.json")`. The liquidity screen's order size remains independent.

A scenario uses flat FX and compounds an assumed effective rate over actual elapsed calendar days divided by 365, including weekends. For measured performance, supply a dated series. This short example illustrates the opening mark and two trading sessions. Longer runs require the entire comparison window, excluding earlier signal history.

```json
{
  "initial_mxn": 20000,
  "fx_fee_bp": 0,
  "benchmark": {
    "kind": "series",
    "source": "Synthetic example, replace with documented sources and cutoffs",
    "marks": [
      {"session":"2024-01-05","mxn_per_usd":20,"outside_index":200},
      {"session":"2024-01-08","mxn_per_usd":22,"outside_index":201},
      {"session":"2024-01-09","mxn_per_usd":18,"outside_index":202}
    ]
  },
  "expenses": [
    {"session":"2024-01-08","book":"top_two","amount_mxn":10}
  ]
}
```

- Supply an MXN total-return index for the alternative actually available to you. Use comparable liquidity, costs and tax assumptions. A quoted annual yield cannot be used as an index. For a CETES rollover, model purchase prices, maturities and reinvestment separately before supplying the series.
- Supply USD exchange rates in pesos per dollar aligned to each valuation cutoff. Record the data sources and timing in `source`. Missing, extra, duplicated and out-of-order dates fail. Only the opening rate affects funding. The reference series has no strategy callback.
- Assign incremental peso bills to the relevant book on execution sessions, including days with no orders. Each book is a standalone alternative. Repeat a shared cost for each alternative that would incur it independently. Existing USD daily expenses are valued at that day's FX rate. Enter each cost once. These bills come from an external budget, without interest or changes to holdings.
- The first row represents starting pesos before conversion. Fund USD once at the opening mark after the entry fee. At each subsequent close, translate broker NAV after trading costs and estimate a single conversion back to pesos. Deduct cumulative external expenses. This valuation includes no forced sale of open holdings, tax model, deposits or withdrawals.

## Reading the result

`report.json` retains the account inputs. Keep it private. Existing USD metrics and `wealth.csv` retain their original meanings. Peso-only expenses affect only the MXN comparison. The daily `mxn.csv` includes cumulative expenses, wealth, outside wealth and the signed difference. Only a completed report represents a successful run.

For each book, `portfolio_pnl_mxn` values USD gains after trading fees at final FX. `currency_pnl_mxn` measures the FX change on the starting USD balance. Add the two, subtract both FX fees and `expenses_mxn`, and the result equals `net_profit_mxn`. The return and maximum drawdown are measured in pesos from the original starting amount. Positive `vs_outside_mxn` and `vs_buy_hold_mxn` mean the strategy finished ahead of the corresponding alternative. Compare each book independently.
