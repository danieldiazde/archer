# How well does Archer choose the next experiment?

The researcher has six credits to investigate twelve changes to a baseline strategy. Each probe costs one credit and returns a noisy estimate of the change in performance after trading costs. The researcher can leave the baseline alone. Because the evaluator knows how the estimates were generated, it can tell whether the researcher picked a good change even when the latest observation was lucky.

This is a simulation of research decisions. It has no price series, trading orders, real returns, model calls or external data requirements. It tests prioritization and selection from an existing set of ideas. It does not test whether an agent can invent good ideas.

## Reproduce the pilot

From the repository root, with a fresh experiment ID in the local registry, run

    uv run --frozen python -m archer.experiments runs/lab register-benchmark config/research_benchmark.json
    uv run --frozen python -m archer.experiments runs/lab run research_v1
    uv run --frozen python -m archer.experiments runs/lab history --synthetic

The [registry](experiments.md) freezes the plan and fingerprints the engine. Running the same ID twice fails. To reproduce the second batch, copy the plan into the ignored runs directory, set `experiment` to `replication_v1` and `seed` to 92741. Register that file, then run the new ID. Keep the budget at 6 and trials per world at 1,000. More trials with the same seed reuse the initial trials.

The completed registry entry contains the summary. Inspect `runs/lab/runs/research_v1/choices.jsonl` for the catalog, memory inputs, queries, confirmations and choices. The corresponding rows in `grades.jsonl` contain the hidden means, grades and actual credits spent. Join by world and trial. Only the evaluator should have access to these files. Synthetic runs are excluded from historical study counts, overlap checks and evidence citations.

## A trial

1. Generate four families with three turnover levels each. Shuffle the candidate order. All policies face the same choices and the same observation for a given candidate and stage.
2. The researcher's immutable `View` includes the catalog, completed probes, any supplied memory and remaining discovery credits. The archive is an earlier synthetic measurement per candidate. Treat it as already collected. A control shuffles the values across identities while preserving their distribution.
3. Spend one credit per unique discovery probe. Policies that reserve a confirmation credit try at most five candidates. Only the best positive estimate can advance. Rejecting that nominee ends the trial. There is no second attempt on the same confirmation data.
4. Record all final choices, then grade them. A separate noisy holdout observation provides a diagnostic. The scorer uses the known net means for the primary metric. Neither enters the scheduler's view, including on later trials.

Each world is a separate task. The archive is regenerated per trial, and policies never train on previous grades. The in-process interface is for trusted policies. Before testing an external agent, send it only the serialized view from a separate process and keep the seed, source, logs and evaluator inaccessible. Use fresh, unreleased cases after developing against this public pilot.

## The answer key

All numbers below are synthetic changes relative to an incumbent worth zero basis points (bp). One bp equals 0.01 percentage points. Trading costs are 10 bp per unit of turnover. Research credits limit the number of observations, independently of trading costs.

- **Null.** Every gross improvement is zero. After costs all changes are harmful.
- **Persistent.** One randomly chosen family has gross gains of 12, 26 and 38 bp at turnover of 0.25, 1 and 3. The net values are 9.5, 16 and 8 bp. All remaining families have zero gross gain.
- **Fee trap.** Start with the persistent case. All high-turnover variants now offer the largest gross gain of 29 bp and lose 1 bp after costs.
- **Shift.** The archive reflects the previously good family. A different family has the advantage during discovery, confirmation and scoring.

Every measurement adds two independent centered Gaussian shocks, one shared within a family (standard deviation 10 bp) and one specific to each candidate (15 bp). The archive, discovery, confirmation and holdout use independent noise streams. These assumptions make replication useful by construction. A second run on unchanged market data would provide no such independence.

## Grading and results

**Simple regret** is the true net value of the best available choice, including keeping the incumbent, minus the true net value chosen. Lower is better. If the best change adds 16 bp and the selected one loses 1 bp, regret is 17 bp. A policy that never changes anything scores zero regret in the null world but misses all 16 bp in the other three.

The table pools the first run (seed 41317) and replication (92741), with 2,000 trials per column. Each row uses the same trials. The last column is the percentage of null trials in which a harmful change was adopted.

| Policy | Null bp | Persistent bp | Fee trap bp | Shift bp | Null changes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Keep incumbent | 0.00 | 16.00 | 16.00 | 16.00 | 0% |
| Random search without confirmation | 4.83 | 11.41 | 12.80 | 11.36 | 81.05% |
| Random with confirmation | 1.32 | 12.05 | 13.01 | 11.93 | 27.55% |
| Shuffled memory | 1.27 | 12.12 | 12.85 | 12.08 | 27.55% |
| Rank by memory | 1.41 | 9.70 | 10.38 | 13.36 | 34.65% |
| Cover families without memory | 1.31 | 11.24 | 12.85 | 11.44 | 27.60% |
| Follow the current leader's family | 1.41 | 10.69 | 10.92 | 12.52 | 34.10% |
| Cover families using memory | 1.43 | 10.59 | 10.71 | 12.04 | 35.55% |
| Memory with strict confirmation | 0.08 | 14.43 | 14.46 | 15.18 | 2.55% |

All search policies except the first random policy require positive independent confirmation. Strict confirmation uses the one-sided 95th percentile of the simulated zero-mean noise for a single locked nominee. That threshold depends on this generator. The strict policy kept the incumbent in 87.05% of persistent trials, illustrating the cost of avoiding false changes.

The report includes the paired difference in regret relative to random with confirmation, and the standard error of that difference across simulated trials. Negative favors the challenger. It also measures the rate of adopting a nonpositive change across all trials, the fraction kept, mean holdout gain and mean credits spent. No result combines worlds into a weighted score. These numbers describe the generator and carry no evidence about real-market profit.

## Testing a new scheduler

Implement a function accepting `View` and returning one available candidate key or `None` to stop. Use `Scheduler` to declare archive access and the confirmation rule. Add it to `POLICIES` before registering a new version. Freeze the budget and evaluation protocol, retain the same controls, then use new seeds. Never award points for the number of positive backtests. Preserve the choice of keeping the incumbent.
