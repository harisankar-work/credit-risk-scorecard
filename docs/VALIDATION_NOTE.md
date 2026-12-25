# Model validation note: consumer loan PD scorecard

**Model version:** scorecard-d4cfebb1 · **Date:** 25 December 2026 · **Prepared by:** Harisankar

**Independence:** the same person built and reviewed this model. A lender would need a separate validation team.

## 1. Conclusion

**Rating:** fit with conditions, for ranking and study only

The scorecard ranks 36-month loans by default risk and estimates lifetime PD. On later loans it ranked moderately well and stayed stable, but its PDs were 1.1 percentage points too low. Its most serious weakness is that it ranks no better than the lender's grade, and worse than the lender's finer sub-grade.

## 2. Purpose and limits of use

- **Use:** ranks 36-month personal loan applicants and estimates lifetime default probability.
- **Not for:** Indian borrowers, rejected applicants, other products, live decisions or regulatory provisioning.

## 3. Data
<!-- split_summary.csv, population_waterfall.csv, missing_by_quarter.csv -->

| | Train | Tune | OOT |
|---|---|---|---|
| Issue months | Sep 2012 to Dec 2013 | Jan to Jun 2014 | Jul 2014 to Sep 2015 |
| Loans | 120,683 | 71,955 | 284,972 |
| Default rate | 12.4% | 13.2% | 14.7% |

**Rows removed:** 1,039,158 issued outside the study window, 650,914 not on a 36-month term, 69,771 joint applications, 33 without a valid ID and 6 without a final status.

**Main data concern:** several credit bureau fields are almost empty in early 2012. Train therefore starts in September 2012.

## 4. Results on later loans
<!-- model_metrics.csv, calibration_summary.csv, stability.csv, segments.csv, purpose_development.csv -->

| Model | AUC (95% interval) | Gini | KS | Brier |
|---|---|---|---|---|
| Scorecard | 0.663 (0.661 to 0.666) | 0.327 | 0.235 | 0.1201 |
| Grade only | 0.664 (0.661 to 0.666) | 0.327 | 0.257 | 0.1206 |
| Sub-grade only | 0.673 (0.670 to 0.675) | 0.346 | 0.256 | 0.1203 |
| XGBoost | 0.679 (0.677 to 0.682) | 0.359 | 0.259 | 0.1189 |

- **Ranking:** the scorecard and grade are level on AUC. The difference is -0.000, with an interval of -0.003 to 0.002. Grade is ahead on KS. On tune the scorecard was ahead of grade by 0.013, and that lead didn't last. It trails sub-grade by 0.009 (0.007 to 0.012) and XGBoost by 0.016.
- **Calibration:** average predicted PD was 13.5% against 14.7% actual. The gap was widest for loans issued in the second quarter of 2015, at 1.8 points.
- **Stability:** score PSI is 0.015, which is stable. The features that moved most were recent accounts opened (0.052) and cards above 75% of their limit (0.039), both still stable.
- **Weakest segment of meaningful size:** small business loans. AUC is 0.578, and predicted PD was 12.5% against 23.1% actual, on 2,484 loans. This isn't drift: on train the gap was 11.4% against 22.9%, but purpose was dropped before anyone checked it.

Stable PSI didn't prevent the calibration gap. The mix of applicants barely changed, but similar applicants defaulted more often.

## 5. Challenge
<!-- sensitivity.csv, class_weight_test.csv, loss_backtest.csv, loss_gap.csv -->

| Question | Test | Result |
|---|---|---|
| Is there leakage? | Allow-list test, source check of all 25 features, alarm at AUC 0.80 | No sign of it |
| Does the scoring code invent signal? | Train on shuffled targets, 40 times | No. The average AUC is 0.506, ranging from 0.378 to 0.624. This test can't detect a leaking feature |
| Does it depend on one feature? | Remove the strongest, FICO | No. AUC falls from 0.663 to 0.656 |
| Are the relationships stable? | Refit on 2013 only | Yes. Every sign holds, with AUC 0.663. Train starts in September 2012, so this removes only four months |
| What if incomes are 10% lower? | Reduce income, raise debt ratios | Average PD rises from 13.5% to 14.4% |
| Would class weights help? | Compare AUC and calibration on tune | No. AUC is unchanged at 0.652, but average PD jumps to 48.2% against 13.2% actual |
| Is loss predicted well? | Predicted against realised loss | 87% of realised loss was predicted. Of the 13.5% shortfall, 10.7 points come from PD, 2.6 from exposure and 0.1 from LGD |

## 6. Findings

| # | Finding | Severity | Effect | Recommended action |
|---|---|---|---|---|
| 1 | Level with the lender's grade, worse than its sub-grade | High | No case for replacing the lender's rating | Use as a challenger. Test whether combining the two helps |
| 2 | PD and loss are too low on later loans | Medium | Loss under-predicted by 13.5% | Recalibrate on recent matured loans, and monitor |
| 3 | Weak on small business loans | Medium | PD about half the actual rate | Exclude them, or model them separately. Purpose fell below the IV limit because these loans are rare |
| 4 | The cut-off falls mainly on lower incomes | Medium | 70% approved at $40,000 or less, against almost 100% above $120,000 | Full fairness review before any use |
| 5 | Approved loans only | Medium | Unknown performance on rejected applicants | Don't use beyond similar approved loans |
| 6 | The time test is retrospective | Medium | 2013 outcomes weren't known in 2014 | Allow for the outcome delay in any real test |
| 7 | Default month is estimated | Low | Affects ECL timing, not the PD target | Use monthly payment history if available |
| 8 | LGD is undiscounted | Medium | True economic LGD is above the 88.8% used | Get recovery dates |
| 9 | Stress settings are assumptions | Low | Stress results are illustrations | Link them to economic data |

| 10 | The freeze check covers the scorecard only | Medium | XGBoost, LGD and the cut-off could change without an alarm. Training was rerun once after the later loans were opened, and only the scorecard is proven unchanged | Add them to the fingerprint before any new test |

## 7. Monitoring, if it were used

The triggers for default, AUC and overrides are proposals, not industry limits.

| Check | How often | Trigger |
|---|---|---|
| Score PSI | Monthly | Above 0.10 watch, above 0.25 investigate |
| Predicted against actual default | Quarterly, by vintage | Gap above 1 point watch, above 2 points recalibrate |
| AUC on matured loans | Quarterly | Below 0.64 |
| Overrides and exceptions | Monthly | Above 5% of decisions |
