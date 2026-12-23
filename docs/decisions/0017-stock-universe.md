# 0017 · Score a broad set of stocks and use ETFs as the benchmark

Accepted · December 23, 2026 · [Decision log](README.md)

## Context

The daily forecasts cover six ETFs. They were a rehearsal for the log and its scoring. ETFs have clean data and do not go bankrupt. But six questions a day teach little about skill, and every stock signal so far can only say what to avoid.

## Evidence

| Source | Finding | What it means here |
| --- | --- | --- |
| [Real-time machine learning in the cross-section, 2025](https://www.lehigh.edu/~xuy219/research/JFE_2025.pdf) | Portfolios built on 18,113 accounting signals kept a gain after costs. Those built on past returns lost. The gain was much smaller in large stocks | Start from reported figures. Expect little in the largest stocks |
| [Multifactor funds](https://pmc.ncbi.nlm.nih.gov/articles/PMC10225753/) | 31 of 32 US funds trailed the S&P 500 through March 2022 | The usual recipe is the opponent, and not the product |
| [Disclosures and language models, 2026](https://arxiv.org/html/2610.24268v1) | Text from quarterly reports predicted slightly better when shown with financial ranks | Give the reader the company's numbers together with the text |
| [Trading agents without look-ahead, 2026](https://arxiv.org/html/2611.19530v1) | Language models that traded freely trailed SPY in 2026 | Let a model score companies. Never let it trade freely |

These are working papers and studies read in part. They guide the design and prove nothing about Archer.

## Decision

- **Universe.** All US-listed companies that file with the SEC and usually trade at least $2 million a day. The [company table](../company-table.md) holds them once per date.
- **ETFs** stay as the benchmark. The six daily series go on.
- **Quant arm first.** It scores every company from prices and reported figures, once a month, on paper.
- **AI arm second, on the same companies.** Add one source at a time: earnings releases, then quarterly reports with the figures, then other announcements, then news. A source stays only if it improves live results.
- **Who benefits next.** One later AI task is to find companies that supply a growing trend. A model already knows how past trends ended, so only live results count.
- **Survival before return.** No borrowing. A limit per stock, and a limit per theme, because stocks of one theme fall together. The numbers need their own decision before the first paper portfolio.

## Alternatives

- More ETFs. Easy, but still few independent bets.
- A few large bets on one theme. One such fund gained 439% in half a year and then [lost 67% in a month](https://wmbdradio.com/2026/07/31/situational-awareness-portfolio-sinks-67-in-july-on-ai-stock-rout-letter-shows/), with borrowed money. A handful of bets also cannot show whether a result was skill.
- Testing the usual recipe on public factor returns first. The studies above already answer most of that. The public returns remain a reference.

## Consequences and review

Free prices leave out companies that failed or were bought, so any test on the past will look too good. The live monthly record is what counts. Review the universe and the data source after six monthly scores.
