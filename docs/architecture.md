# How Archer works

Archer is a Python package with several command-line entry points. The paths below share contracts and accounting code. They run independently.

## Follow a core decision

```mermaid
flowchart TD
    A["Daily bars and distributions"] --> B["Validate core membership and sessions"]
    B --> C{"Which run?"}
    C -->|Study| D["Freeze panel and register plans"]
    D --> E["Replay independent books"]
    C -->|Forward| F["Read previous close and settle pending orders"]
    F --> G["Compute views and lock next proposals"]
    G --> H[("Private closing records")]
    H -->|Next session| F
    E --> I["Wealth paths and comparisons"]
```

Start with [core.py](../src/archer/core.py) and its [parity and failure tests](../tests/test_core.py). The historical runner draws decisions from prefixes of the frozen panel. The forward runner rebuilds the most recent 253 sessions, [reconciles overlapping bars](decisions/0010-revisions.md), updates each book and records its next decision before the next open. Initialization starts in cash. The ledger applies the next opening price only after the decision is fixed.

| Responsibility | Code | Boundary |
| --- | --- | --- |
| Eligibility and daily inputs | [Investable universe](../src/archer/investable.py), [daily data](../src/archer/data/daily.py), [calendar](../src/archer/sessions.py) | Fixed profiles use current screening. [Point-in-time replay](point-in-time.md) needs separate dated evidence. |
| Proposals | [Strategy](../src/archer/strategy.py), [allocation](../src/archer/allocation.py) | A policy implements `decide(snapshot)`. Targets are absolute basis points. Cash takes the remainder. |
| Single asset | [Risk review](../src/archer/risk.py), [ledger](../src/archer/ledger.py), [comparison](comparison.md) | One optional reconsideration followed by a hard cap. See [journal semantics](paper-ledger.md). |
| Multiple assets | [Portfolio](../src/archer/portfolio.py), [basket simulator](../src/archer/baskets.py) | Validate the joint budget, settle from one cash account and mark holdings. The core runner does not invoke the single-asset reviewer. |
| Evaluation | [Experiment registry](../src/archer/experiments/), [capital](../src/archer/capital.py) | Compare normalized portfolios and separately funded accounts. No automatic selection. |

A target of zero exits. Abstention generally retains shares. Repeating a weight after a gap can trade. A failed decision must remain distinguishable from an intentional hold. The next-open model solves fractional trades using the opening price. A real auction would require executable quantities or an appropriate order type before that price is known.

## Follow a forecast

```mermaid
flowchart TD
    A["Daily bars and VIX"] --> B["Check each asset"]
    B --> C["Settle questions whose window has ended"]
    B --> D["Ask every arm"]
    D --> E{"Before the next open?"}
    E -->|Yes| F[("Append to the log")]
    E -->|No| G["Record nothing"]
    C --> F
    F --> H["Compare arms on shared questions"]
```

The [daily run](../src/archer/forecasts/daily.py) asks the [arms](../src/archer/forecasts/arms.py), writes to the [log](../src/archer/forecasts/log.py) and leaves [scoring](../src/archer/forecasts/score.py) separate. It shares no state with the paper books. No forecast sizes a position yet.

## Separate systems

- [Forecast research](forecast.md) preserves raw snapshots, builds validated features and scores purged walk-forward forecasts. [Scheduled HAR](../src/archer/models/scheduled_har.py) uses a dedicated checkpoint per series and schedule. Forecast accuracy does not measure portfolio performance.
- [Operations](operations.md) records feed receipts and health. Its raw bars do not automatically feed the core runner. The inspector reads completed basket exports and collection state.
- The [synthetic benchmark](research-benchmark.md) grades search policies against known simulated answers. The evaluator has privileged information. A future untrusted researcher should receive only the bounded observation through an isolated interface.

## State and recovery

| Location | Purpose |
| --- | --- |
| `config/` and `reports/` | Versioned configurations and selected public outputs. |
| `data/bronze/`, `data/silver/`, `data/evals/` | Local forecast inputs and derived artifacts. |
| `<root>/experiments.sqlite` and `<root>/runs/` | Registration receipts, plans, inputs, results and per-study reports. |
| `<root>/forecasts.sqlite` | Forecasts, failures and outcomes in one chained file. |
| `<root>/core.sqlite` | Closing records including inputs, holdings, pending orders, fills and digests. |

Use an ignored root under `runs/`. Back up the whole run with writers stopped or use consistent database backups. Keep the matching revision and environment. Verify restoration separately before resuming. A checksum detects accidental changes but cannot prove when an owner learned a fact. See the [handoff](roadmap.md).

## Target design

Several independent strategies would submit drafts to a shared allocator. A separate risk check would review combined exposure before net orders reached a paper broker. This future path needs attribution, conflict handling and reconciliation. Today the five competing core books are independent experiments. Adding their balances together would misrepresent the available capital.
