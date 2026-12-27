# 0013 · Use log-HAR with the VIX as the risk baseline for SPY

Baseline accepted · Replacement rule proposed · [Decision log](README.md)

## Context

An AI arm is only worth paying for if it beats the best cheap alternative. HAR was the baseline because it was already built. The [July study](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/docs/forecast.md) also compared it with a GARCH and a VIX forecast that were never adjusted to the measured target, which favored HAR.

## Evidence

Exploratory walk-forward on the S&P 500 index, forecasting 2004–2018, refit every 21 sessions, QLIKE loss. The table shows how much lower the loss is than `har`.

| Model | 1 session | 5 sessions | 21 sessions |
| --- | ---: | ---: | ---: |
| `log_har` | 3.9% | 8.9% | 13.4% |
| `log_har_vix` | 13.4% | 19.6% | 19.6% |

The next-day gain held in 2004–2008, 2009–2013 and 2014–2018. Most of the 21-session gain came from 2004–2008. Thirteen models were compared with HAR, and a leverage term did slightly better still. Boosted trees did worse than `log_har_vix`. To reproduce the table, take a daily VIX history and an older version of Archer. [Its script](https://github.com/danieldiazde/archer/blob/bf289a0079d027e82f24415326307c63b62b95aa/scripts/compare_baselines.py) was removed with the [old code](0020-only-what-runs.md).

```sh
uv run --frozen python scripts/compare_baselines.py vix-daily.csv
```

The run used the bundled S&P 500 prices in the `arch` package and [this copy of Cboe's VIX history](https://github.com/datasets/finance-vix). It covers one index before 2019. Archer's log uses SPY and other ETFs, where this is untested.

## Decision

Use `log_har_vix` as the baseline for SPY and `log_har` for the other ETFs until the log shows otherwise. Keep `har` and `naive` running for reference.

**Proposed rule for replacing a baseline.** Name one challenger in advance. Require at least 250 shared sessions, a lower loss at one and five sessions, p below 0.05 at one session, and no worse coverage. Judge once at the agreed date. Improvement comes mainly from better inputs. Refitting monthly instead of never changed the 21-session loss by about 1%.

## Consequences and review

News that merely moves the VIX no longer counts as an AI success. The index study also showed that this variance measure runs well below close-to-close variance. Calibrate it before using any forecast to size a position. Review the choice after 250 sessions.
