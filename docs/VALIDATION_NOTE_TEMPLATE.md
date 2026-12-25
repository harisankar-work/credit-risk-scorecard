# Model validation note: consumer loan PD scorecard

Maximum three pages. Replace every `TBD` with a number from `reports/`, and name the source file in a comment.

**Model version:** TBD · **Date:** TBD · **Prepared by:** TBD

**Independence:** the same person built and reviewed this model, with an AI assistant. A lender would need a separate validation team.

## 1. Conclusion

**Rating:** TBD (fit for its stated use / fit with conditions / not fit)

In three sentences: what the model does, how well it held up on later loans, and the most serious weakness.

## 2. Purpose and limits of use

- **Use:** ranks 36-month personal loan applicants and estimates lifetime default probability.
- **Not for:** Indian borrowers, rejected applicants, other products, live decisions or regulatory provisioning.

## 3. Data

| | Train | Tune | OOT |
|---|---|---|---|
| Issue months | TBD | TBD | TBD |
| Loans | TBD | TBD | TBD |
| Default rate | TBD | TBD | TBD |

Rows removed and why: TBD. Main data concern: TBD.

## 4. Results on later loans

| Model | AUC (95% interval) | Gini | KS | Brier |
|---|---|---|---|---|
| Scorecard | TBD | TBD | TBD | TBD |
| Grade only | TBD | TBD | TBD | TBD |
| XGBoost | TBD | TBD | TBD | TBD |

- **Ranking:** TBD
- **Calibration:** average predicted PD TBD against actual TBD
- **Stability:** score PSI TBD. Features that moved most: TBD
- **Weakest segment:** TBD

## 5. Challenge

| Question | Test | Result |
|---|---|---|
| Is there leakage? | Allow-list test, shuffled target | TBD |
| Does it depend on one feature? | Remove the strongest | TBD |
| Are the relationships stable? | Refit on 2013 only | TBD |
| Would class weights help? | Compare AUC and calibration | TBD |
| Is loss predicted well? | Predicted against realised loss | TBD |

## 6. Findings

| # | Finding | Severity | Effect | Recommended action |
|---|---|---|---|---|
| 1 | TBD | TBD | TBD | TBD |

These limits apply whatever the results show. Rate each one:

- Approved loans only, so there is selection bias.
- The time test is retrospective.
- Default month is estimated from the last payment date.
- LGD is undiscounted, because recoveries have no dates.
- Stress settings are assumptions.

## 7. Monitoring, if it were used

| Check | How often | Trigger |
|---|---|---|
| Score PSI | Monthly | Above 0.10 watch, above 0.25 investigate |
| Predicted against actual default | Quarterly, by vintage | TBD |
| AUC on matured loans | Quarterly | TBD |
| Overrides and exceptions | Monthly | TBD |
