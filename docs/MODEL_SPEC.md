# Model specification

## 1. PD scorecard

### Binning

- Use `src/binning.py` on train only. It cuts a feature into 20 equal-sized groups, then merges neighbours until risk only rises or only falls, every bin is large enough and at most 6 remain. Aim for 3 to 6 bins, each with at least 5% of loans and both outcomes present.
- Prefer a steady rise or fall in risk. Allow another shape only with a written business reason.
- Group rare categories. Give missing values their own bin.
- A category never seen in train gets the rare group's WoE. If train had no rare group, it gets 0 (average risk).
- A missing bin without both outcomes gets a WoE of 0.
- Flag the feature as one-sided when a group of at least 5% of loans has only good or only bad loans. Merging hides such a group, so its IV can look harmless.

WoE for a bin = ln(share of all good loans ÷ share of all bad loans)

IV = Σ (share of goods − share of bads) × WoE

A positive WoE means safer than average.

### Selection

1. Drop features with IV below 0.02.
2. Investigate any feature with IV above 0.5, or with the one-sided flag, before using or dropping it.
3. Where two WoE features correlate above 0.7, keep the higher IV, or the easier one to explain.
4. Fit the logistic regression on default. With this WoE definition, every coefficient should be **negative**. Remove features with the wrong sign, one at a time.
5. Aim for 8 to 12 features. Compare candidates on tune.

Use L2 logistic regression with no class weights. Log each feature that was dropped, and why.

### Class imbalance

Defaults are the minority, but logistic regression doesn't need balanced classes to estimate probabilities. Resampling or class weights push predicted PDs far above the real default rate, which would overstate ECL. Handle imbalance by using AUC, KS and calibration instead of accuracy, and by choosing the cut-off separately.

M4 tests this directly by comparing the champion with a class-weighted version.

### Calibration

Fit a one-variable logistic regression on tune, using the model's log-odds as input. Apply it to all scores. Report OOT calibration before and after.

### Points

```
factor = PDO / ln(2)
offset = base_score - factor * ln(base_odds)
score  = offset + factor * ln((1 - PD) / PD)
```

Defaults: a score of 600 means 20 good loans for each bad one, and every 40 points doubles the odds. A higher score is safer. Calculate points from the calibrated PD, and publish points for each bin.

## 2. Benchmarks

| Model | Question it answers |
|---|---|
| Grade only: train default rate by grade | Do we add anything to the lender's own rating? |
| XGBoost on the same raw features | What does explainability cost? |

Tune XGBoost with a small search of at most 20 combinations, scored on tune. Calibrate it the same way as the champion.

## 3. Validation

| Area | Measure | Reading |
|---|---|---|
| Ranking | AUC, Gini = 2 × AUC − 1, KS | Can it separate good from bad? |
| Accuracy of PD | Brier score, predicted vs actual by decile, calibration slope and intercept | Is a 10% PD really about 10%? |
| Stability | PSI | Has the population changed? |
| Uncertainty | 500 bootstrap samples, 95% interval | Is a gap between models real? |

PSI = Σ (OOT share − train share) × ln(OOT share ÷ train share), using train deciles. Common rule of thumb: below 0.10 stable, 0.10 to 0.25 watch, above 0.25 investigate. These are conventions, not regulatory limits.

For model comparisons, bootstrap the **difference** in AUC on the same resampled loans.

No target AUC is set in advance. Above 0.80 triggers a leakage check.

### Sensitivity tests

1. Remove the strongest feature and refit. How far does AUC fall?
2. Refit on 2013 loans only. Do coefficients keep their signs?
3. Reduce every applicant's income by 10%. How do PDs move?
4. Shuffle the train target 40 times. The average OOT AUC should be close to 0.50. One shuffle can land far from 0.50 by chance.

### Findings scale

- **High:** could change the decision or invalidate a result.
- **Medium:** limits where the model can be used.
- **Low:** documentation or minor improvement.

## 4. LGD and EAD

For defaulted loans:

```
EAD = funded_amnt - total_rec_prncp
LGD = 1 - (recoveries - collection_recovery_fee) / EAD
```

- Exclude loans with EAD of zero or less, and report how many.
- Limit LGD to between 0 and 1, and report how many values were changed.
- EAD here is unpaid principal only. It leaves out accrued interest.
- Recoveries have no dates, so LGD is not discounted. Real economic LGD would be higher.

**LGD model:** EAD-weighted average on train, by loan size band and purpose. Use the overall average for any segment with fewer than 500 defaults. Compare it with a single overall average on tune. Keep the simpler one unless segments reduce the error clearly.

## 5. ECL-style calculation

For each loan and month t from 1 to 36:

```
ECL = Σ  PD_lifetime × f(t) × EAD(t) × LGD × DF(t)
```

- `f(t)`: share of defaults that happen in month t, from the train timing curve. It adds up to 1. Put defaults timed after month 36 into month 36.
- `EAD(t)`: scheduled balance after payment `max(t − 4, 0)`, because default is dated four months after the last payment.
- `DF(t) = 1 / (1 + annual rate / 12)^t`, using the loan's interest rate as an approximation of the effective interest rate.

Scheduled balance after k payments, with i the monthly rate, n the number of payments and P the amount:

```
B(k) = P × ((1+i)^n − (1+i)^k) / ((1+i)^n − 1)
```

- **12-month ECL:** sum of months 1 to 12.
- **Lifetime ECL:** sum of months 1 to 36.

Report both. Don't assign loans to Stage 1, 2 or 3, because the data has no monthly history to show a significant increase in credit risk.

The scheduled balance ignores prepayments, so EAD may be overstated.

### Worked example for the unit test

₹10,000 loan, 12% a year, 36 months, lifetime PD 15%, LGD 90%, and defaults spread evenly over months 4 to 36 (1/33 each):

- 12-month ECL = **308.33**
- Lifetime ECL = **679.65**

### Scenarios

| Scenario | PD odds | LGD | Weight |
|---|---|---|---|
| Base | × 1.0 | + 0 points | 60% |
| Mild stress | × 1.25 | + 5 points | 30% |
| Severe stress | × 1.75 | + 10 points | 10% |

Apply the multiplier to the odds, `PD / (1 − PD)`, then convert back so PD stays below 1. Limit LGD to 1.

These are **illustrative assumptions**, not a macroeconomic model or RBI figures. Report each scenario and the weighted total.

### Backtest

On OOT, compare undiscounted predicted lifetime loss with realised loss, `Σ EAD × LGD`. Report the ratio overall, by score band and by issue quarter. Split the gap into PD, LGD and EAD effects where possible.

## 6. Cut-off

Approve loans with PD at or below the cut-off.

For each cut-off on tune, report:

- Approval rate by number and amount, as a share of loans LendingClub already approved.
- Default rate among approved loans.
- Realised principal loss.
- Net return = all payments received − collection fees − amount funded, before funding and operating costs. Recoveries are already in `total_pymnt`, so don't add them again.
- **Loss reduction beyond volume:** compare with declining the same number of loans at random, averaged over 200 draws.

The last measure matters. Declining 10% of loans at random also cuts loss by roughly 10%, so quoting total loss reduction alone would overstate the model.

The owner chooses the cut-off on tune and writes the reason. Report OOT once.

Check approval rates across income bands and home ownership. Describe any large gaps. The data has no protected characteristics, so this is not a full fairness test.
