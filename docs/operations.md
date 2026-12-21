# Decision inspector and daily collection

The inspector is a read-only HTML export. It works offline. The collection view diagnoses market data delivery. The decision replay reads a separate, completed [basket study](baskets.md). Collecting a bar never constitutes a trading decision.

## Try the synthetic example

From the repository root, run the following command with uv.

    uv run --frozen python scripts/demo_inspector.py

Open `runs/Archer-Inspector.html` locally. Pick a strategy and comparison. The slider visits every settlement, including sessions with no strategy call. Previous and next decision jump to scheduled reviews. The date at the top is the time of the collection status check. The slider date is the simulated settlement date. The chart shows the whole historical path, including later observations that were unavailable to the strategy.

The example uses six invented price histories, an 85-session comparison and two simulated collection attempts. It deliberately omits one ticker from the second collection to illustrate a partial response. No market account, external assets, model calls or network access are required after installing dependencies. The demo and exports refuse to overwrite an existing HTML file.

## Collect one session

Configure credentials through the process environment. Do not put them in commands, notebooks, Git, exported reports or screenshots. Use a dedicated private directory with persistent storage. The default `runs/operations` is ignored by Git. The default catalog is `config/paper_universe.json`. Pass the same `--config`, `--root` and `--source` to each operation. A changed catalog or source has a separate history.

| Source | Environment variables | Scheduled collection window, New York |
| --- | --- | --- |
| alpaca | APCA_API_KEY_ID and APCA_API_SECRET_KEY | From 16:30. Use historical SIP data with an end time of 16:00, including early-close days. |
| massive | MASSIVE_API_KEY | From 20:30. The [Basic plan's daily release](https://massive.com/knowledge-base/article/on-the-free-basic-plan-when-can-i-pull-the-previous-trading-days-data) is scheduled for 20:15. |

    uv run --frozen python -m archer.operations collect --source alpaca
    uv run --frozen python -m archer.operations status --source alpaca
    uv run --frozen python -m archer.operations export --source alpaca --output runs/collection.html
    uv run --frozen python -m archer.operations export --source alpaca --basket runs/review-01/core --output runs/review.html

The last example requires a completed basket folder with `report.json` and `events.jsonl`. Use the [fixed-basket instructions](investable.md) to create it. The inspector rechecks the standard policies on logged signals, validates proposal IDs and observed weights, recomputes settlements and checks terminal wealth. It distinguishes abstention, unchanged targets and unscheduled days. A custom strategy's recorded order can be inspected without invoking its code. Intermediate trading inputs and decisions are visible in the exported file. Keep it private.

The inspector cannot independently authenticate input data or detect coordinated edits to a journal and its report. The displayed input hash is the basket runner's recorded hash. The journal omits warm-up history, so replay cannot independently reconstruct all signal inputs. The fixed-basket reader does not accept other journal schemas.

### Timing, retries and failure states

- The due session advances at the stated time on XNYS trading days, respecting local daylight saving time. Before the deadline or on a holiday the previous due session remains the target. Pass `--session YYYY-MM-DD` to collect an earlier eligible date. The actual receipt timestamp remains unchanged by backfill.
- [Alpaca bars](https://docs.alpaca.markets/us/reference/stockbars) are requested in groups of up to 100 symbols, following page tokens. [Massive grouped bars](https://massive.com/knowledge-base/article/how-can-i-get-the-daily-prices-for-all-stocks-using-massives-market-data) use one request per session. Only configured symbols are retained. Timestamps are interpreted in New York. Both feeds request unadjusted prices. Sources are never silently combined.
- This stage verifies positive volume, consistent OHLC, symbol coverage and session dates. It does not supply split factors, dividends, membership history, verified security IDs or delisting recoveries. Reconcile these separately before using raw prices for signals, fills or performance. Never substitute a late observation for a decision with an earlier cutoff.
- The SQLite database stores the selected normalized bars, request and receipt times, diagnostics and a checksum per attempt. The first complete session is reused. A failed or partial request can be retried. Repeated complete requests make no additional API calls. This is a single-host, single-writer collector. A crash before commit leaves no new record. A new vendor revision needs a separate collection namespace.
- `collect` and `status` return JSON. Exit 0 means all configured bars passed for the requested or due session. Exit 2 indicates missing or unverified coverage, or invalid CLI usage. Treat any other nonzero exit, malformed result or absent heartbeat as a job failure. `export` can display errors and does not assert collection success.
- Run `status` independently after the expected collection window. It checks the latest due day, reports the last complete session and provides a short notice with a deduplication key. It cannot confirm that every earlier session was collected. The status command does not send notifications.

## Deployment plan

For the pilot, schedule a short-lived process on one persistent host. For example, run one collection at 20:35 New York time, retry a failed request at 20:50 and check status at 21:00 from an independent monitor. Earlier checks are possible for Alpaca alone. The monitor must also detect a failed host or a missing job. Keep a daily summary separate from urgent incidents. Deliver one notification per incident and a recovery when coverage returns. A backfill after a missed decision window must stay labeled as late.

A managed scheduled container would require durable external storage and conditional writes before replacing this single-host setup. Never rely on a container's temporary disk for the operating database. A future authenticated viewer should expose the latest receipt, active decision stage, risk checks, reviewed alternatives, model cost and evidence references. Keep all brokerage credentials outside the viewer. No scheduler, hosting account, delivery channel or live execution is activated by these commands.
