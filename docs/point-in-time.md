# Which stocks could the strategy have chosen?

Use one event file for one universe. Supply the listings, membership changes, prices and optional filings that were observable over time. The [fixed baskets](investable.md) remain a separate research control. Today's fund holdings cannot establish membership on an earlier date.

## Try a change without a data subscription

Run the following from the repository root in a POSIX shell. This fixture makes two fictional stocks trade at constant prices. A change announced earlier takes effect at the Monday open. Use a fresh input filename and output folders on each run.

```sh
uv run --frozen python - <<'PY'
from datetime import date
from archer.point_in_time.events import Listing, Membership, Quote, cutoff
from archer.sessions import window

days = window(date(2024, 9, 24), 256)
with open("example.jsonl", "x") as stream:
    for name, old in [("OLD", True), ("NEW", False)]:
        first = dict(sid=name, source="demo", effective=days[0], available_at=cutoff(days[0]))
        events = [
            Listing(**first, symbol=name, state="active"),
            Membership(**first, included=old),
            Membership(sid=name, source="demo", effective=date(2024, 9, 23),
                       available_at=cutoff(date(2024, 9, 9)), included=not old),
        ]
        for day in days:
            events.append(Quote(sid=name, source="demo", effective=day,
                                available_at=cutoff(day), open=10, close=10, volume=2000000))
        for event in events:
            print(event.model_dump_json(), file=stream)
PY
uv run --frozen python -m archer.point_in_time example.jsonl runs/scan --start 2024-09-20 --screen-only
uv run --frozen python -m archer.point_in_time example.jsonl runs/book --start 2024-09-19 --end 2024-09-23 --policy equal
```

Thursday's decision buys OLD on Friday. Friday's decision sells OLD and buys NEW on Monday. At 10 bp per leg, three trades reduce $100,000 to about $99,700.50. Tuesday's closing mark completes the run. Inspect the orders and signed trades in `journal.jsonl`. Use only a completed `report.json` for results.

## Supply evidence

Use JSON Lines, one object per record. Every record needs a `kind`, a stable security ID `sid`, a provenance reference `source`, an ISO date `effective` and a timezone-aware ISO timestamp `available_at`. Keep a manifest mapping sources to archived input files and checksums. Use the later of release and actual receipt for forward collection. A current download of revised history has today's receipt time. Retrospective release assumptions must be identified separately.

| Kind | Additional fields | Meaning |
| --- | --- | --- |
| listing | symbol, state, optional cash_per_share | Start with the listing date. Supply changes to active, halted, bankrupt, acquired or delisted status. Keep the same ID on renames. A reused ticker requires a different ID. |
| member | included | Boolean, effective at the open. Seed the full roster and supply explicit additions and removals. Include known nonmembers. |
| quote | open, close, volume, optional split and dividend | Completed daily session. Use USD and consistent share units. Split is new shares per old share, default 1. Dividend is cash per old share, default 0. Never apply a split twice. |
| fact | metric, value | Fiscal period end with publication time. Encode period, units and definition in the metric. A null value withdraws the observation. Facts appear on eligible rows. The allocation policies do not consume them yet. |

Use XNYS sessions except for fiscal period ends. Quotes cannot be available before their close. Later versions replace the same security, kind, effective date and metric only from their availability onward. Conflicts at identical timestamps fail. A valid file can still omit whole securities or misstate dates. Reconcile independently against the source roster, corporate actions and publication history.

## Observation and execution

- Both dates are inclusive decision sessions. The default observation is 18:00 New York time. For a one-off diagnostic use `--screen-only` with optional `--at 2024-09-21T12:00:00-04:00` between Friday's close and Monday's open. This writes `screen.json` without requiring future prices. The paper run requires data through the session after the last decision.
- Membership and listing status apply to the next open using information already visible. Prices and financial periods stop at the decision session. A new listing must have aged through the lookback. Require 253 consecutive closes and positive final volume. The $100,000 reference order may use at most 1% of median daily traded value over 20 sessions. Adjust with `--order-usd` and `--participation-bp`. This screens capacity without capping actual orders.
- A missing current quote or history gap for a seasoned active member, unknown active membership or empty catalog blocks scoring. The diagnostic can still show individual reasons. An included member without listing evidence fails validation. When the eligible set is empty, Archer records zero targets for any remaining holdings. An already empty book abstains. A custom strategy that abstains while an exit is required stops the run. A halt on a holding, missing execution bar or unknown payout stops the run. Preserve the partial journal for diagnosis.
- Choose `equal`, `top_two` (252-session total return) or `inverse_vol` (63-session volatility). Shortening `--min-closes` to 20–252 is for diagnostics or policies with sufficient inputs. Reconsider every 21 sessions and on any change in eligibility. The latter can increase turnover. The decision binds to both the dated screen and book.
- Existing positions outside a new allocation are sold at the next open if tradable. The [shared ledger](baskets.md) charges both sides at `--cost-bp` (default 10). A terminal event requires explicit cash per old share, possibly zero, already known at decision time and payable on the effective date. Stock conversions, uncertain recoveries and delayed proceeds require separate modeling.

The runner uses one in-memory tape, fractional fills and zero interest. It omits spreads, impact, taxes, execution outages and brokerage restrictions. It cannot infer missing historical members or certify vendor timestamps. Keep inputs and results local. No scheduler, provider subscription, AI call or live order is involved.
