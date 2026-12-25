# Architecture

A local batch pipeline. There is no server, API or web app, because a reviewer needs to judge the risk work and not the hosting.

## Data flow

```mermaid
flowchart LR
  A[Raw CSV] --> B[(DuckDB: stg_loans)]
  B --> C[(int_population)]
  C --> D[(mart_model<br/>features + target)]
  C --> E[(mart_outcomes<br/>payments + recoveries)]
  D --> F[WoE + logistic scorecard]
  D --> G[Benchmarks: grade, XGBoost]
  F --> H[Frozen model]
  H --> I[OOT validation]
  G --> I
  H --> J[ECL engine]
  E --> J
  H --> K[Cut-off analysis]
  E --> K
  I --> L[reports/]
  J --> L
  K --> L
  L --> M[Power BI, validation note, README]
```

`mart_model` and `mart_outcomes` are separate on purpose. Training code can't reach repayments or recoveries by accident.

## Folders

```
credit-risk-scorecard/
├── README.md  PROGRESS.md
├── requirements.txt  pyproject.toml  .gitignore
├── config/project.yaml
├── data/             ignored by git
│   ├── raw/          original download, never edited
│   ├── interim/      risk.duckdb
│   └── processed/    parquet used by Python
├── sql/
│   ├── 01_staging.sql
│   ├── 02_population.sql
│   ├── 03_marts.sql
│   ├── 04_vintage.sql
│   └── 05_data_quality.sql
├── src/
│   ├── run.py        stage runner
│   ├── config.py     load and validate config
│   ├── db.py         connection, run SQL files
│   ├── ingest.py     load, population, data checks
│   ├── vintage.py    default curves, timing, grade table, charts
│   ├── fixture.py    synthetic loans
│   ├── features.py   allow-list, split loading
│   ├── binning.py    WoE bins for one feature
│   ├── scorecard.py  logistic model, feature selection, points
│   ├── benchmarks.py grade-only and XGBoost
│   ├── metrics.py    AUC, KS, Gini, PSI, calibration, bootstrap
│   ├── train.py      fit, calibrate and freeze
│   ├── validate.py   tests on later loans
│   ├── charts.py     shared chart style
│   ├── loss.py       LGD, EAD, timing curve, ECL, scenarios
│   ├── cutoff.py     approval and loss trade-off
│   └── export.py     Power BI tables
├── tests/
├── models/           ignored by git
├── sample/           ignored by git, all output from --sample runs
├── reports/
│   ├── tables/  figures/  powerbi/
├── powerbi/          the .pbix file
└── docs/
```

## Module contracts

| Module | Takes | Returns | Must not |
|---|---|---|---|
| `db` | SQL file, config | DuckDB tables | Hold business logic in Python strings |
| `ingest` | Raw file, config | `stg_loans`, `int_population`, quality reports | Delete odd values, or carry on after a stop rule breaks |
| `vintage` | `int_population` | Curves by issue quarter, train timing curve, grade table | Read out-of-time loans |
| `features` | Split name | X, y, IDs | Return OOT unless `allow_oot=True` is passed |
| `binning` | One train feature, y | Bins, WoE, IV | Change its bins when scoring |
| `scorecard` | Train X, y | Bins, model, points table | See tune or OOT when fitting |
| `train` | Train and tune | Frozen model, model card | Change the model once OOT has been opened |
| `validate` | Frozen models, OOT | Results, stability, sensitivity | Save a refitted model |
| `metrics` | y, PD | Dictionaries or tables | Read files or fit anything |
| `loss` | PD, loan terms, LGD, timing | ECL per loan and segment | Use realised OOT outcomes as inputs |
| `cutoff` | PD, outcomes | Trade-off table | Choose the cut-off on OOT |
| `export` | Reports | Aggregated files | Export loan-level rows |

Only the validate, ECL, cut-off and export stages may pass `allow_oot=True`, and only when a frozen model exists.

## Table grain

| Table | One row per |
|---|---|
| `stg_loans` | Loan ID in the source file, all statuses |
| `int_population` | Loan that passes every filter |
| `int_vintage` | Loan issued before the out-of-time period, with estimated default month |
| `mart_model` | Loan, with features, target and split |
| `mart_outcomes` | Loan, with payments, recoveries, realised EAD and default month |

## Choices and trade-offs

| Choice | Why | Cost |
|---|---|---|
| DuckDB | Real SQL on a 1.6 GB file with 16 GB RAM and no server | Less recognised than PostgreSQL. The SQL transfers with small changes |
| Logistic regression with WoE as champion | Standard for scorecards, explainable, gives points | May rank slightly worse than XGBoost |
| XGBoost as challenger only | Shows what explainability costs | Extra dependency |
| Grade-only benchmark | Tests whether the model adds anything to the lender's own rating | It may win, and that must be reported |
| Split by date | Matches how a lender uses a model | Usually gives lower scores than a random split |
| Aggregated Power BI exports | Fast, and safe to publish | No loan-level drill-down |

## Reproducibility

- Fixed seed in the config, pinned package versions.
- Each run writes `reports/run_manifest.json`: time, git commit, config hash, row counts, stage, status and data source (`real` or `synthetic`).
- `--sample` runs write only under `sample/`, so synthetic numbers can't replace real ones.
- Stages run in this order: ingest, vintage, features, train, validate, ecl, cutoff, export.
- SQL files can be rerun safely, using `CREATE OR REPLACE`.
- Set DuckDB's memory limit from the config. The default of 8 GB leaves room for Windows and Power BI.
- Use `pathlib` for paths, so the project runs on Windows and Linux.

## Tests that matter

1. Feature list equals the allow-list.
2. Outcome columns are absent from `mart_model`.
3. Splits don't overlap and are in date order.
4. OOT access without a frozen model raises an error.
5. Metrics match hand-worked examples.
6. ECL matches the worked example in `MODEL_SPEC.md`.
7. Bins learned on train are unchanged after scoring OOT.
8. The population waterfall adds up.
9. The full pipeline runs on the fixture.
