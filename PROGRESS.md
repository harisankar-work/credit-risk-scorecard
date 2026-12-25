# Progress

**Current milestone:** M1 done, awaiting owner review
**Out-of-time set opened:** no
**Frozen model version:** none

| Milestone | Status | Evidence |
|---|---|---|
| M0 Skeleton | Done | 101 tests and ruff pass. Code review: 7 findings, all fixed. Two fixture builds have the same SHA-256. Real header has all 41 required columns. Binning module built early, not yet connected to a stage |
| M1 Data load and quality | Done | 500,819 loans in the population. Waterfall reconciles, IDs are unique, no conversion failures, snapshot is 6 months after the last maturity. See `reports/tables/population_waterfall.csv` and `data_quality.csv` |
| M2 Vintage analysis | Not started | |
| M3 Features and split | Not started | |
| M4 PD scorecard | Not started | |
| M5 Validation | Not started | |
| M6 LGD, EAD, ECL | Not started | |
| M7 Cut-off | Not started | |
| M8 Power BI | Not started | |
| M9 Write-up | Not started | |

## Next step

Review M1, decide the question below, then start M2.

## Open questions

- **Before M3:** six credit bureau fields are almost empty in the first quarter of 2012, and `tot_cur_bal` is empty until the third (`missing_by_quarter.csv`). In train, "missing" would partly mean "issued early in 2012". Should train start in September 2012 instead? M2 is not affected.
- **For M6:** a few defaulted loans have a last payment after month 36, which may be a recovery payment. Check this before building the default timing curve.
- Issue-month default rates in M1 cover the out-of-time months, as `DATA_SPEC.md` requires. No model has been built, and nothing was chosen from them.

- Windows Smart App Control blocked two scikit-learn files the first time each was loaded, then allowed them. If an import fails with an Application Control error, run it again.
