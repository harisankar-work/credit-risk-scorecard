# Data specification

Source: LendingClub accepted loans, 2007 to 2018 Q4, from Kaggle. About 2.26 million rows, 151 columns and 1.6 GB.

This spec was written before the real file was opened. M1 must confirm each column and format. If the file differs, stop and record it in `DECISIONS.md`.

## Loading

Read every column as text, then cast. Verified pattern in DuckDB:

```sql
SELECT
  TRY_CAST(id AS BIGINT)                                        AS loan_id,
  TRY_STRPTIME(TRIM(issue_d), '%b-%Y')::DATE                    AS issue_month,
  TRY_CAST(REGEXP_EXTRACT(term, '(\d+)', 1) AS INTEGER)         AS term_months,
  TRY_CAST(REPLACE(TRIM(int_rate), '%', '') AS DOUBLE)          AS int_rate_pct,
  TRIM(loan_status)                                             AS loan_status
FROM read_csv('data/raw/accepted_2007_to_2018Q4.csv.gz',
              all_varchar = true, header = true, null_padding = true)
WHERE TRY_CAST(id AS BIGINT) IS NOT NULL;
```

The filter on `id` removes summary footer rows. `TRY_CAST` returns null on failure, so count nulls before and after every cast.

## Population

Apply in this order and record the row count after each step.

1. Valid, unique `loan_id`.
2. `term_months = 36`. The 60-month loans have had less time to finish.
3. `application_type` is individual.
4. Issued from January 2012 to September 2015.
5. Status doesn't start with "Does not meet the credit policy".
6. Final status is known: Fully Paid, Charged Off or Default.

**Why stop at September 2015?** A 36-month loan issued then ends in September 2018. Charge-off can follow several months of missed payments, so the loan needs extra time to settle. Later loans that have already finished are mostly early payoffs or early defaults, and keeping only those would bias the default rate.

**Check in M1:** find the snapshot date from the latest `last_pymnt_d`. Confirm it is at least five months after the last loan's final due date. Report the share removed by step 6 for every issue month. If any month exceeds 1%, stop and ask.

## Target

`default_flag = 1` for Charged Off or Default, and `0` for Fully Paid. This is a **lifetime** default over a 36-month loan, not a 12-month default.

## Splits

| Split | Issue months | Use |
|---|---|---|
| Train | Sep 2012 to Dec 2013 | Bins, model fitting, LGD, timing curve |
| Tune | Jan 2014 to Jun 2014 | Feature choice, calibration, cut-off |
| OOT | Jul 2014 to Sep 2015 | One final test |

Train started in January 2012 in the first draft. M1 found that several credit bureau fields are almost empty for the first months, so it now starts in September 2012. Earlier loans stay in the vintage curves.

This is a retrospective test. In real life, outcomes for 2013 loans would not have been known in 2014. State this limit in the validation note.

## Allowed features

Everything here should be known at application. This is an allow-list: a column not on it can't enter the model.

| Group | Source columns |
|---|---|
| Loan request | `loan_amnt`, `purpose` |
| Income and job | `annual_inc`, `emp_length`, `home_ownership`, `verification_status` |
| Bureau score | `fico_range_low` |
| Debt | `dti`, `revol_bal`, `revol_util`, `bc_util`, `tot_cur_bal`, `total_bc_limit` |
| Credit history | `earliest_cr_line`, `open_acc`, `total_acc`, `mort_acc` |
| Recent credit seeking | `inq_last_6mths`, `acc_open_past_24mths`, `mths_since_recent_inq` |
| Past trouble | `delinq_2yrs`, `pub_rec`, `mths_since_last_delinq`, `percent_bc_gt_75` |

Derived features:

- `loan_to_income = loan_amnt / annual_inc`, null when income is zero or less.
- `credit_age_months` = months from `earliest_cr_line` to `issue_month`.

Missing values get their own bin. A missing `mths_since_last_delinq` usually means no delinquency, which is information.

## Used for comparison only

`grade`, `sub_grade`, `int_rate` and `installment` reflect LendingClub's own risk view. They stay out of the champion model. Use `grade` for the benchmark, and `int_rate` for ECL discounting and return.

## Excluded, with reasons

| Columns | Reason |
|---|---|
| `last_fico_range_*`, `last_credit_pull_d` | Updated after the loan was issued |
| `total_pymnt*`, `total_rec_*`, `out_prncp*`, `last_pymnt_*`, `next_pymnt_d` | Repayment outcomes |
| `recoveries`, `collection_recovery_fee` | Exist only after default |
| `hardship_*`, `settlement_*`, `debt_settlement_flag*`, `pymnt_plan` | Happen after trouble starts |
| `funded_amnt`, `funded_amnt_inv` | Set after the application. Used only in loss work |
| `zip_code`, `addr_state` | Can act as a proxy for protected groups |
| `emp_title`, `title`, `desc` | Free text, hard to justify in a scorecard |

## Outcome fields for loss work

Keep these only in `mart_outcomes`: `funded_amnt`, `int_rate`, `total_pymnt`, `total_rec_prncp`, `total_rec_int`, `total_rec_late_fee`, `recoveries`, `collection_recovery_fee`, `last_pymnt_d`.

Check on the data that `total_pymnt` is close to principal + interest + late fees + recoveries. Report the share of loans within $1. If `total_rec_prncp` turns out to include recoveries, the LGD formula must change.

**Default month (approximate):**

```sql
COALESCE(DATE_DIFF('month', issue_month, last_pymnt_month), 0) + 4
```

The next instalment is missed one month after the last payment, and the loan is 90 days late three months after that. There is no monthly payment history, so this is an estimate. Check whether `last_pymnt_d` ever reflects a recovery payment, which would make default look later than it was.

## Data checks

- Unique loan IDs and valid dates.
- Raw nulls against cast failures for every field used.
- Income, DTI and utilisation ranges. Flag odd values. Do not delete them silently.
- Default rate by issue month, looking for jumps.
- Missing % for each feature by issue quarter, looking for fields that appear partway through.
- Principal received is never above the funded amount by more than $1.

## Known limits

- US borrowers of one online lender, 2012 to 2015.
- Approved loans only. The model can't say how rejected applicants would have behaved.
- No monthly history, so no roll rates, true staging or behavioural score.
