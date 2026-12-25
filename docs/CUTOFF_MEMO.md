# Decision memo: where to set the PD cut-off

**Status: provisional.** The 22% cut-off was set from tune loans. No file proves that this happened before the later loans were opened. It still needs a final decision.

## Recommendation

Approve loans with a predicted lifetime PD of 22% or less, **if** funding and running costs are higher than what the declined loans would earn. That was 5.7% of the amount lent on tune, and 2.9% when tested on later loans. If costs are lower, declining these loans loses money.

## Why 22%
<!-- cutoff_tune.csv, column band_return -->

On tune, loans with a PD just below 22% returned about 9 cents per dollar lent. Loans between 22% and 23% returned about 8 cents, and those between 23% and 25% about 5 cents. These are lifetime returns before funding and running costs.

22% is a judgement, not a precise optimum. The drop on tune starts nearer 23%.

## The trade-off on later loans
<!-- cutoff_oot.csv -->

| Cut-off | Approved | Default rate | Loss avoided | Same number declined at random | Net return | Declined loans earned |
|---|---|---|---|---|---|---|
| 19% | 80.6% | 12.0% | 32.3% | 19.4% | -8.8% | 3.7% |
| **22%** | **88.7%** | **12.9%** | **20.4%** | **11.3%** | **-4.0%** | **2.9%** |
| 25% | 94.0% | 13.7% | 11.9% | 6.1% | -1.4% | 1.9% |

"Net return" is the change against approving every loan, before funding costs. "Declined loans earned" is their lifetime return per dollar lent.

**The model's own effect is 9.1 points.** Of the 20.4% of loss avoided, 11.3 points would come from simply lending less.

## Against the lender's own rating
<!-- cutoff_lender.csv. Added after the later loans were opened, for reporting only -->

Each row declines the same number of later loans, chosen a different way.

| Declined by | Loss avoided | Net return |
|---|---|---|
| Scorecard | 20.4% | -4.0% |
| Grade | 24.0% | -7.5% |
| Sub-grade | 24.4% | -7.1% |

The lender's rating avoids more loss but gives up more return, because the loans it rates riskiest also pay the highest interest.

## Who is affected
<!-- cutoff_groups.csv -->

- **Income:** 70% of applicants earning $40,000 or less are approved, against almost 100% of those above $120,000.
- **Home:** 82% of renters are approved, against 96% of those with a mortgage.

The lower-income and renting groups did default more often, but the gaps are large. The data has no protected characteristics, so this is not a fairness test.

## Limits

- Every loan here had already been approved by LendingClub.
- The cut-off uses PD only. It ignores the interest rate each borrower pays.
- PDs were about 1 point too low on later loans.
- Funding and running costs aren't in the data, and the decision depends on them.
