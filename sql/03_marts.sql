-- The table the PD models read, and a separate table of outcomes for loss work.
-- Keeping them apart means training code can't reach repayments by accident.

-- One row per loan in a split. Columns are listed one by one: this is the allow-list from
-- docs/DATA_SPEC.md, so a new source column can never slip in. Loans issued before the
-- train period starts belong to no split and are left out.
CREATE OR REPLACE TABLE mart_model AS
SELECT
    loan_id,
    CASE
        WHEN issue_month BETWEEN getvariable('train_from') AND getvariable('train_to') THEN 'train'
        WHEN issue_month BETWEEN getvariable('tune_from')  AND getvariable('tune_to')  THEN 'tune'
        WHEN issue_month BETWEEN getvariable('oot_from')   AND getvariable('oot_to')   THEN 'oot'
    END AS split,
    issue_month,
    grade, sub_grade,  -- for the lender's benchmarks and reporting only, never features
    -- Loan request
    loan_amnt, purpose,
    -- Income and job
    annual_inc, emp_length, home_ownership, verification_status,
    -- Bureau score
    fico_range_low,
    -- Debt
    dti, revol_bal, revol_util, bc_util, tot_cur_bal, total_bc_limit,
    -- Credit history
    open_acc, total_acc, mort_acc,
    -- Recent credit seeking
    inq_last_6mths, acc_open_past_24mths, mths_since_recent_inq,
    -- Past trouble
    delinq_2yrs, pub_rec, mths_since_last_delinq, percent_bc_gt_75,
    -- Derived
    CASE WHEN annual_inc > 0 THEN loan_amnt / annual_inc END AS loan_to_income,
    date_diff('month', earliest_cr_month, issue_month)       AS credit_age_months,
    default_flag
FROM int_population
WHERE split IS NOT NULL
ORDER BY loan_id;

-- What happened afterwards. EAD here is unpaid principal only.
CREATE OR REPLACE TABLE mart_outcomes AS
SELECT
    loan_id,
    funded_amnt,
    int_rate_pct,
    total_pymnt,
    total_rec_prncp,
    total_rec_int,
    total_rec_late_fee,
    recoveries,
    collection_recovery_fee,
    last_pymnt_month,
    CASE WHEN default_flag = 1 THEN funded_amnt - total_rec_prncp END AS realised_ead,
    CASE WHEN default_flag = 1 THEN
        COALESCE(date_diff('month', issue_month, last_pymnt_month), 0)
            + getvariable('months_from_last_payment_to_default')
    END AS default_month
FROM int_population
JOIN mart_model USING (loan_id, issue_month, default_flag)
ORDER BY loan_id;
