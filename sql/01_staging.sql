-- Load the raw loans as text, then convert each field to its proper type.
--
-- Loading as text first matters: a value that can't be converted becomes null, and
-- keeping the text lets 05_data_quality.sql count every one of those failures.

-- One row per line of the source file, only the columns the project uses.
CREATE OR REPLACE TABLE raw_loans AS
SELECT
    row_number() OVER () AS source_row,
    -- Identity and population filters
    id, issue_d, term, loan_status, application_type,
    -- Allowed features
    loan_amnt, purpose, annual_inc, emp_length, home_ownership, verification_status,
    fico_range_low, dti, revol_bal, revol_util, bc_util, tot_cur_bal, total_bc_limit,
    earliest_cr_line, open_acc, total_acc, mort_acc, inq_last_6mths, acc_open_past_24mths,
    mths_since_recent_inq, delinq_2yrs, pub_rec, mths_since_last_delinq, percent_bc_gt_75,
    -- Comparison only: these hold the lender's own view of risk
    grade, sub_grade, int_rate, installment,
    -- Outcomes, for loss work only
    funded_amnt, total_pymnt, total_rec_prncp, total_rec_int, total_rec_late_fee,
    recoveries, collection_recovery_fee, last_pymnt_d
FROM read_csv(getvariable('raw_file'), all_varchar = true, header = true, null_padding = true);

CREATE OR REPLACE TEMP MACRO to_number(x) AS TRY_CAST(TRIM(x) AS DOUBLE);
CREATE OR REPLACE TEMP MACRO to_percent(x) AS TRY_CAST(REPLACE(TRIM(x), '%', '') AS DOUBLE);
CREATE OR REPLACE TEMP MACRO to_month(x) AS TRY_STRPTIME(TRIM(x), '%b-%Y')::DATE;

-- One row per valid loan ID, all statuses. This is population step 1: it drops the
-- summary lines at the foot of the file and any repeated ID, keeping the first copy.
CREATE OR REPLACE TABLE stg_loans AS
SELECT
    source_row,
    TRY_CAST(TRIM(id) AS BIGINT)                            AS loan_id,
    to_month(issue_d)                                       AS issue_month,
    TRY_CAST(REGEXP_EXTRACT(term, '(\d+)', 1) AS INTEGER)   AS term_months,
    TRIM(loan_status)                                       AS loan_status,
    TRIM(application_type)                                  AS application_type,

    to_number(loan_amnt)                                    AS loan_amnt,
    TRIM(purpose)                                           AS purpose,
    to_number(annual_inc)                                   AS annual_inc,
    TRIM(emp_length)                                        AS emp_length,
    TRIM(home_ownership)                                    AS home_ownership,
    TRIM(verification_status)                               AS verification_status,
    to_number(fico_range_low)                               AS fico_range_low,
    to_number(dti)                                          AS dti,
    to_number(revol_bal)                                    AS revol_bal,
    to_percent(revol_util)                                  AS revol_util,
    to_percent(bc_util)                                     AS bc_util,
    to_number(tot_cur_bal)                                  AS tot_cur_bal,
    to_number(total_bc_limit)                               AS total_bc_limit,
    to_month(earliest_cr_line)                              AS earliest_cr_month,
    to_number(open_acc)                                     AS open_acc,
    to_number(total_acc)                                    AS total_acc,
    to_number(mort_acc)                                     AS mort_acc,
    to_number(inq_last_6mths)                               AS inq_last_6mths,
    to_number(acc_open_past_24mths)                         AS acc_open_past_24mths,
    to_number(mths_since_recent_inq)                        AS mths_since_recent_inq,
    to_number(delinq_2yrs)                                  AS delinq_2yrs,
    to_number(pub_rec)                                      AS pub_rec,
    to_number(mths_since_last_delinq)                       AS mths_since_last_delinq,
    to_percent(percent_bc_gt_75)                            AS percent_bc_gt_75,

    TRIM(grade)                                             AS grade,
    TRIM(sub_grade)                                         AS sub_grade,
    to_percent(int_rate)                                    AS int_rate_pct,
    to_number(installment)                                  AS installment,

    to_number(funded_amnt)                                  AS funded_amnt,
    to_number(total_pymnt)                                  AS total_pymnt,
    to_number(total_rec_prncp)                              AS total_rec_prncp,
    to_number(total_rec_int)                                AS total_rec_int,
    to_number(total_rec_late_fee)                           AS total_rec_late_fee,
    to_number(recoveries)                                   AS recoveries,
    to_number(collection_recovery_fee)                      AS collection_recovery_fee,
    to_month(last_pymnt_d)                                  AS last_pymnt_month
FROM raw_loans
WHERE TRY_CAST(TRIM(id) AS BIGINT) IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY TRY_CAST(TRIM(id) AS BIGINT) ORDER BY source_row) = 1;
