# Progress

**Current milestone:** all built, waiting for the owner's review
**Out-of-time set opened:** yes, on 2026-12-25, after the model was frozen
**Frozen model version:** scorecard-d4cfebb1

| Milestone | Status | Evidence |
|---|---|---|
| M0 Skeleton | Done | 101 tests and ruff pass. Code review: 7 findings, all fixed. Two fixture builds have the same SHA-256. Real header has all 41 required columns. Binning module built early, not yet connected to a stage |
| M1 Data load and quality | Done | 500,819 loans in the population. Waterfall reconciles, IDs are unique, no conversion failures, snapshot is 6 months after the last maturity. See `reports/tables/population_waterfall.csv` and `data_quality.csv` |
| M2 Vintage analysis | Done | 10 quarters, no curve falls, and every final point equals its default rate (`vintage_check.csv`). |
| M3 Features and split | Done | Leakage tests pass. No feature needs investigating (`univariate.csv`) |
| M4 PD scorecard | Done | Ten features, all with the expected sign. Points add up by hand for three invented applicants (`points_examples.csv`) |
| M5 Validation | Done | AUC 0.663, level with the lender's grade and 0.009 behind its sub-grade (`model_metrics.csv`). Findings are in `VALIDATION_NOTE.md` |
| M6 LGD, EAD, ECL | Done | The worked example is reproduced. Segments add up to the total. 87% of realised loss was predicted (`loss_backtest.csv`) |
| M7 Cut-off | Provisional | 22% PD chosen on tune. **The owner should confirm it** (`CUTOFF_MEMO.md`) |
| M8 Power BI | Done | Three pages in `powerbi/credit_risk.pbix`. The five headline numbers match `powerbi_reconciliation.csv` on screen |
| M9 Write-up | Drafted | README, validation note and memo |

## Next step

The owner reviews the choices below, then the work can be committed.

A separate review was run after M7. It found no leakage and no formula errors. Its main finding, that the scorecard trails the lender's sub-grade, is now in every document. Not fixed: the freeze check still covers only the scorecard (finding 10 in `docs/VALIDATION_NOTE.md`).

## Observations on M2

1. Loans issued in 2013 defaulted less than those from 2012. Their final rates were 11.9% to 12.8%, against 12.8% to 14.2%. Rates rose again in 2014, to 13.5% by the second quarter.
2. Defaults build up fastest between about months 11 and 22, slow down after month 30, and almost stop after month 39.
3. Between Q4 2013 and Q2 2014, default rates rose within each grade from A to D, and the lender also moved towards riskier grades. The share of A and B loans fell from 60% to 55%.

## Open questions for the owner

- Is 22% the right cut-off? See `docs/CUTOFF_MEMO.md`.
- Are you happy with train starting in September 2012? See `docs/DECISIONS.md`.

## Notes

- Windows Smart App Control blocked two scikit-learn files the first time each was loaded, then allowed them. If an import fails with an Application Control error, run it again.
