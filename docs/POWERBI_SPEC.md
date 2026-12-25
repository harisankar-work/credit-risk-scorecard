# Power BI specification

The export stage writes the tables to `reports/powerbi/` as CSV. The report is in `powerbi/`.

## Tables

| Table | One row per | Columns |
|---|---|---|
| `dim_quarter` | Issue quarter | quarter_key, quarter_label, sort_order, split |
| `dim_band` | Score band | band_key, band_label, min_score, max_score, sort_order |
| `dim_purpose` | Loan purpose | purpose_key, purpose_label |
| `fact_portfolio` | Quarter, band, purpose | loans, funded_amount, defaults, sum_pd, realised_loss, ecl_12m_base, ecl_life_base, ecl_life_mild, ecl_life_severe, ecl_life_weighted |
| `fact_vintage` | Quarter, months on book | cohort_loans, cumulative_defaults |
| `fact_cutoff` | Split, cut-off | cutoff_pd, approval_rate, default_rate, realised_loss, net_return, random_loss, loss_reduction, random_loss_reduction, return_change, declined_return |
| `fact_metrics` | Split, model, metric | value, ci_low, ci_high |

Join each dimension to its facts with one-to-many, single-direction relationships. Leave `fact_cutoff` and `fact_metrics` unconnected. Export counts and sums, not averages, so totals stay correct when filtered.

Export `fact_portfolio` for tune and OOT only. Combine any cell with fewer than 20 loans into "Other" purpose.

## Measures

```DAX
Number of loans = SUM ( fact_portfolio[loans] )

Funded Amount = SUM ( fact_portfolio[funded_amount] )

Default Rate = DIVIDE ( SUM ( fact_portfolio[defaults] ), [Number of loans] )

Average PD = DIVIDE ( SUM ( fact_portfolio[sum_pd] ), [Number of loans] )

Calibration Gap = [Average PD] - [Default Rate]

Lifetime ECL = SUM ( fact_portfolio[ecl_life_base] )

ECL Coverage = DIVIDE ( [Lifetime ECL], [Funded Amount] )

Severe Stress Uplift =
DIVIDE ( SUM ( fact_portfolio[ecl_life_severe] ) - [Lifetime ECL], [Lifetime ECL] )

Realised Loss Rate = DIVIDE ( SUM ( fact_portfolio[realised_loss] ), [Funded Amount] )

Vintage Default Rate =
DIVIDE ( SUM ( fact_vintage[cumulative_defaults] ), SUM ( fact_vintage[cohort_loans] ) )
```

Show `Vintage Default Rate` with months on book on the axis. Without it, the measure adds the same cohort many times.

## Pages

**1. Portfolio: where is the risk?**
Cards for loans, default rate, lifetime ECL and coverage. Default rate and ECL by score band. ECL by purpose. Slicers for split and quarter.

**2. Model: can we trust it?**
Predicted against actual default rate by score band. AUC with intervals for the three models. Vintage curves. Calibration gap by quarter.

**3. Decision: where should we draw the line?**
Approval rate against realised loss, for the model and for random declines. A table of the chosen cut-off and two alternatives. A what-if input for funding and running costs, showing whether declining pays. One sentence stating the recommendation.

## Design

- Titles state the finding, such as "The two riskiest bands hold [X]% of expected loss". Fill in X from results.
- Use one accent colour, with grey for context. Use red only for a breach or a warning.
- Label simulated stress results "illustrative".
- Add a footer: "LendingClub 36-month loans, US, 2014 to 2015. Not RBI or IFRS 9 compliant."

## Reconcile before publishing

Check these against `reports/tables/` for the OOT split: loan count, default rate, lifetime ECL, realised loss, and approval rate at the chosen cut-off.
