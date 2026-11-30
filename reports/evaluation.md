# Evaluation report

Run: `20260920T061718Z`

This checked-in report measures deterministic retrieval only. Repair, sandbox, cost, and refusal metrics remain explicitly `not_run` until a configured model and OrbStack engine are available.

## Retrieval ablations

| Mode | File R@1 | File R@3 | Symbol R@3 | Symbol R@10 | File MRR |
|---|---:|---:|---:|---:|---:|
| lexical | 0.067 | 0.667 | 0.667 | 0.667 | 0.322 |
| dense | 0.067 | 1.000 | 0.933 | 1.000 | 0.378 |
| hybrid | 0.067 | 0.933 | 0.933 | 1.000 | 0.372 |

## Validity notes

- Fifteen repairable cases and three refusal controls are materialized as independent repositories.
- Sealed tests and gold fault metadata remain outside indexed repos.
- No hosted model calls are made by this retrieval evaluation.
- Do not convert these localization results into repair-success claims.
