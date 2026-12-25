# Implementation plan

Target: three to four weeks at 10 to 12 hours a week. The estimates are planning guesses that include the owner's review time.

If time runs short, cut in this order: XGBoost tuning, the third Power BI page, stress weights. Never cut the leakage tests, out-of-time validation or validation note.

| # | Milestone | Hours | Output |
|---|---|---|---|
| M0 | Project skeleton | 2 | Runner, config, fixture, passing tests |
| M1 | Data load and quality | 5 | Clean loan table, reconciliation report |
| M2 | Vintage analysis | 4 | Default curves by issue month |
| M3 | Features and split | 4 | Model table, leakage tests |
| M4 | PD scorecard | 6 | Frozen champion and challenger |
| M5 | Validation | 5 | OOT results, stability, calibration |
| M6 | LGD, EAD, ECL | 5 | Expected loss by segment and scenario |
| M7 | Cut-off | 4 | Approval and loss trade-off |
| M8 | Power BI | 5 | Three-page report |
| M9 | Write-up | 4 | Validation note, README, CV line |

## M0. Skeleton

- Create the folders in `ARCHITECTURE.md`, and a config loader that fails on missing keys.
- Build `src/run.py` with stages. An unbuilt stage exits with a clear message.
- Build a synthetic fixture generator: about 5,000 fake loans with a fixed seed and the raw file's column names and text formats. Include deliberate faults: a footer row, duplicate IDs, null last payment dates, an unmatured vintage and a policy-exception status.

**Done when:** tests and ruff pass, and the fixture is reproducible.

## M1. Data load and quality

- Load the raw file as text into DuckDB, then cast in SQL as `DATA_SPEC.md` describes.
- Confirm every column in the allow-list and outcome list exists. Report any missing.
- Build `stg_loans`, then `int_population` with the filters.
- Write a waterfall: rows in, rows removed by each filter, rows out.
- Run the data checks and write `reports/tables/data_quality.csv`.

**Done when:** the waterfall reconciles exactly, IDs are unique, each cast failure is counted, and the maturity assumption is confirmed from the data's own snapshot date.

**Stop and ask if:** unresolved loans exceed 1% in any mature issue month.

## M2. Vintage analysis

- Calculate cumulative default rate by issue quarter and months on book, using SQL window functions.
- Calculate default rate, volume and average interest rate by grade and by issue quarter.
- Plot the vintage curves and the default timing curve.

**Done when:** the curves never fall, each final point equals that vintage's default rate, and the owner has written three observations in plain English.

## M3. Features and split

- Build `mart_model` with allow-listed features, target, split and segment fields. Keep outcome columns in a separate table, `mart_outcomes`, joined only for loss work.
- Assign splits by issue month from the config.
- Write leakage tests: feature list equals allow-list, no outcome column in `mart_model`, no ID overlap between splits, and dates in order.
- Produce a univariate table on train: missing %, IV, one-sided flag, and default rate by bin.

**Done when:** the leakage tests pass, and any feature with IV above 0.5 or the one-sided flag has been investigated in writing.

## M4. PD scorecard

- Fit WoE bins on train. Review each bin for size, direction and business sense.
- Fit the logistic regression, apply the selection rules, and convert to points.
- Fit the benchmarks: LendingClub grade only, and XGBoost.
- Calibrate on the tune split. Freeze the model with its version, config hash and training date range.
- As a side experiment, compare `class_weight="balanced"` with the champion on tune. Report AUC and calibration for both.

**Done when:** every coefficient has the expected sign, points can be recalculated by hand for three sample loans, and the frozen files exist. The OOT set is still unopened.

## M5. Validation

- Score OOT once. Report AUC, Gini, KS, Brier score and calibration by decile, with bootstrap confidence intervals.
- Calculate score PSI and feature PSI, train against OOT.
- Report performance by issue quarter, income band, loan size and purpose.
- Compare the champion with both benchmarks.
- Run the sensitivity tests in `MODEL_SPEC.md`.
- Run the `model-validator` agent and record its findings.

**Done when:** all results are in `reports/`, and weaknesses are listed with severity. If OOT results are poor, report them. Do not go back and tune against OOT.

## M6. LGD, EAD and ECL

- Calculate realised EAD and LGD for defaulted loans, with a reconciliation of the payment fields.
- Build segment LGD, the default timing curve and the monthly ECL calculation.
- Report 12-month and lifetime ECL for the OOT portfolio, by score band and purpose, under base and stress.
- Backtest: predicted lifetime loss against realised loss on OOT.

**Done when:** the unit test reproduces the worked example in `MODEL_SPEC.md`, segments add up to the total, and the backtest gap is explained.

## M7. Cut-off

- Build the approval and loss trade-off on tune, and let the owner choose the cut-off.
- Apply it once to OOT. Report approval rate, realised loss, net return and the comparison with random declines.
- Write a one-page decision memo: recommendation, trade-off, who is affected, limits.

**Done when:** the recommendation is chosen on tune and reported on OOT, and the memo separates the model's effect from simply lending less.

## M8. Power BI

- Export the aggregated tables in `POWERBI_SPEC.md`, with a data dictionary.
- The owner builds the pages and adds the measures.
- Reconcile five headline numbers between Power BI and `reports/`.

**Done when:** all five match, and page screenshots are saved in `reports/figures/`.

## M9. Write-up

- Fill in the validation note from `reports/` only.
- Write the README: problem, result, one chart, method, limits, how to run. Keep it to one screen before the details.
- Write the CV line and a 90-second spoken explanation using measured results.
- Check the repo has no raw data, loan-level data or personal file paths before publishing.

**Done when:** a fresh clone passes `python -m src.run --stage all --sample`, and every number in the README traces to a file in `reports/`.

CV line, to complete with real results:

> Built a PD scorecard and ECL-style loss model on [X] loans in SQL and Python, validated on later-period loans (Gini [X]), and recommended a cut-off that reduced realised loss by [X]% at [X]% approval.
