-- Check the loaded data before anyone trusts it. Odd values are reported, never deleted.

-- 1. Conversion failures. Both sides count the same loans, so any extra nulls after
--    conversion are values that could not be read.
CREATE OR REPLACE TABLE rpt_cast_check AS
WITH before AS (
    FROM (
        UNPIVOT (
            SELECT count(COLUMNS('(.*)')) AS '\1'
            FROM raw_loans
            WHERE source_row IN (SELECT source_row FROM stg_loans)
        ) ON COLUMNS(*) INTO NAME raw_field VALUE filled_before
    )
),
after AS (
    FROM (
        UNPIVOT (SELECT count(COLUMNS('(.*)')) AS '\1' FROM stg_loans)
        ON COLUMNS(*) INTO NAME field VALUE filled_after
    )
),
renamed(raw_field, field) AS (
    VALUES ('id', 'loan_id'), ('issue_d', 'issue_month'), ('term', 'term_months'),
           ('earliest_cr_line', 'earliest_cr_month'), ('int_rate', 'int_rate_pct'),
           ('last_pymnt_d', 'last_pymnt_month')
)
SELECT
    raw_field,
    COALESCE(renamed.field, raw_field)                      AS staged_field,
    (SELECT count(*) FROM stg_loans)                        AS loans,
    (SELECT count(*) FROM stg_loans) - filled_before        AS nulls_before,
    (SELECT count(*) FROM stg_loans) - filled_after         AS nulls_after,
    filled_before - filled_after                            AS cast_failures
FROM before
LEFT JOIN renamed USING (raw_field)
LEFT JOIN after ON after.field = COALESCE(renamed.field, raw_field)
WHERE raw_field <> 'source_row'
ORDER BY cast_failures DESC, raw_field;

-- 2. Unresolved loans and default rate for each issue month in the study window.
CREATE OR REPLACE TABLE rpt_issue_month AS
SELECT
    issue_month,
    count(*)                                                AS loans_before_status_filter,
    count(*) FILTER (WHERE failed_step = 6)                 AS unresolved,
    count(*) FILTER (WHERE failed_step = 6) / count(*)      AS unresolved_share,
    count(*) FILTER (WHERE failed_step IS NULL)             AS loans,
    SUM(default_flag)::BIGINT                               AS defaults,
    AVG(default_flag)                                       AS default_rate
FROM stg_loans
JOIN int_filter_status USING (loan_id)
LEFT JOIN (SELECT loan_id, default_flag FROM int_population) USING (loan_id)
WHERE failed_step IS NULL OR failed_step = 6
GROUP BY issue_month
ORDER BY issue_month;

-- 3. Missing share of each field by issue quarter. A field that is empty for early
--    loans and full for later ones was added partway through.
CREATE OR REPLACE TABLE rpt_missing AS
FROM (
    UNPIVOT (
        SELECT
            date_trunc('quarter', issue_month)::DATE AS issue_quarter,
            1 - count(COLUMNS('^(?:loan_amnt|purpose|annual_inc|emp_length|home_ownership|verification_status|fico_range_low|dti|revol_bal|revol_util|bc_util|tot_cur_bal|total_bc_limit|earliest_cr_month|open_acc|total_acc|mort_acc|inq_last_6mths|acc_open_past_24mths|mths_since_recent_inq|delinq_2yrs|pub_rec|mths_since_last_delinq|percent_bc_gt_75|last_pymnt_month)$')) / count(*) AS '\0'
        FROM int_population
        GROUP BY 1
    ) ON COLUMNS(* EXCLUDE issue_quarter) INTO NAME field VALUE missing_share
)
ORDER BY field, issue_quarter;

-- 4. One line per check. "stop" breaks a rule the project depends on. "review" is odd
--    but may be genuine. "info" is a fact worth recording.
CREATE OR REPLACE TABLE rpt_data_quality AS
WITH
snapshot AS (
    SELECT
        max(last_pymnt_month) AS snapshot_month,
        date_diff('month',
                  getvariable('issue_to') + to_months(getvariable('term_months')),
                  max(last_pymnt_month)) AS months_after_maturity
    FROM stg_loans
),
payments AS (
    SELECT
        *,
        abs(total_pymnt - (total_rec_prncp + total_rec_int + total_rec_late_fee + recoveries))
            <= getvariable('payment_tolerance') AS adds_up,
        abs(total_pymnt - (total_rec_prncp + total_rec_int + total_rec_late_fee))
            <= getvariable('payment_tolerance') AS adds_up_without_recoveries
    FROM int_population
),
repeated_rows AS (
    SELECT TRY_CAST(TRIM(id) AS BIGINT) AS loan_id, * EXCLUDE (id, source_row)
    FROM raw_loans
    WHERE TRY_CAST(TRIM(id) AS BIGINT) IS NOT NULL
    QUALIFY count(*) OVER (PARTITION BY TRY_CAST(TRIM(id) AS BIGINT)) > 1
),
repeated AS (
    SELECT loan_id, copies, versions
    FROM (SELECT loan_id, count(*) AS copies FROM repeated_rows GROUP BY loan_id)
    JOIN (SELECT loan_id, count(*) AS versions
          FROM (SELECT DISTINCT * FROM repeated_rows) GROUP BY loan_id) USING (loan_id)
),
month_change AS (
    SELECT max(abs(change)) AS largest
    FROM (SELECT default_rate - lag(default_rate) OVER (ORDER BY issue_month) AS change
          FROM rpt_issue_month)
),
missing_change AS (
    SELECT field, max(abs(change)) AS largest
    FROM (SELECT field, missing_share
                 - lag(missing_share) OVER (PARTITION BY field ORDER BY issue_quarter) AS change
          FROM rpt_missing)
    GROUP BY field
),
-- rule says how value compares with its limit. No rule means nothing to judge.
checks(sort_order, check_name, value, rule, limit_value, severity) AS (
    -- Rules the project depends on
    SELECT 1, 'Waterfall minus loans in int_population',
           (SELECT min(rows_left) FROM rpt_waterfall) - (SELECT count(*) FROM int_population),
           'equal to', 0, 'stop'
    UNION ALL
    SELECT 2, 'Repeated loan IDs in int_population', count(*) - count(DISTINCT loan_id),
           'equal to', 0, 'stop' FROM int_population
    UNION ALL
    SELECT 3, 'Months from last maturity to the snapshot', months_after_maturity,
           'at least', getvariable('min_months_after_maturity'), 'stop' FROM snapshot
    UNION ALL
    SELECT 4, 'Highest unresolved share in an issue month', max(unresolved_share),
           'at most', getvariable('max_unresolved_share'), 'stop' FROM rpt_issue_month
    UNION ALL
    -- Source file
    SELECT 5, 'Rows without a valid loan ID',
           count(*) FILTER (WHERE TRY_CAST(TRIM(id) AS BIGINT) IS NULL),
           NULL, NULL, 'info' FROM raw_loans
    UNION ALL
    SELECT 6, 'Extra copies of a loan ID', COALESCE(SUM(copies - 1), 0),
           NULL, NULL, 'info' FROM repeated
    UNION ALL
    SELECT 7, 'Repeated loan IDs whose copies differ', count(*) FILTER (WHERE versions > 1),
           'equal to', 0, 'review' FROM repeated
    UNION ALL
    SELECT 8, 'Values that could not be converted', SUM(cast_failures),
           'equal to', 0, 'review' FROM rpt_cast_check
    UNION ALL
    SELECT 9, 'Loans without an issue month', count(*) FILTER (WHERE issue_month IS NULL),
           'equal to', 0, 'review' FROM stg_loans
    UNION ALL
    -- Payments, in the study population. Checks 11 and 12 test whether principal already
    -- includes recoveries. If it did, 12 would be high and the LGD formula would be wrong.
    SELECT 10, 'Share of loans whose payments add up', AVG(adds_up::INT),
           'at least', getvariable('min_payment_match'), 'review' FROM payments
    UNION ALL
    SELECT 11, 'Share of recovered loans that add up with recoveries counted separately',
           AVG(adds_up::INT), 'at least', getvariable('min_payment_match'), 'review'
    FROM payments WHERE recoveries > getvariable('payment_tolerance')
    UNION ALL
    SELECT 12, 'Share of recovered loans that add up without counting recoveries',
           AVG(adds_up_without_recoveries::INT),
           'at most', round(1 - getvariable('min_payment_match'), 6), 'review'
    FROM payments WHERE recoveries > getvariable('payment_tolerance')
    UNION ALL
    SELECT 13, 'Loans repaying more principal than was funded',
           count(*) FILTER (WHERE total_rec_prncp > funded_amnt + getvariable('payment_tolerance')),
           'equal to', 0, 'review' FROM int_population
    UNION ALL
    -- Unusual values, in the study population
    SELECT 14, 'Income of zero or less', count(*) FILTER (WHERE annual_inc <= 0),
           'equal to', 0, 'review' FROM int_population
    UNION ALL
    SELECT 15, 'Income above the review limit',
           count(*) FILTER (WHERE annual_inc > getvariable('max_annual_inc')),
           'equal to', 0, 'review' FROM int_population
    UNION ALL
    SELECT 16, 'Debt-to-income below 0 or above the review limit',
           count(*) FILTER (WHERE dti < 0 OR dti > getvariable('max_dti')),
           'equal to', 0, 'review' FROM int_population
    UNION ALL
    SELECT 17, 'Revolving utilisation below 0 or above the review limit',
           count(*) FILTER (WHERE revol_util < 0 OR revol_util > getvariable('max_utilisation')),
           'equal to', 0, 'review' FROM int_population
    UNION ALL
    SELECT 18, 'Bankcard utilisation below 0 or above the review limit',
           count(*) FILTER (WHERE bc_util < 0 OR bc_util > getvariable('max_utilisation')),
           'equal to', 0, 'review' FROM int_population
    UNION ALL
    SELECT 19, 'Last payment dated before the loan was issued',
           count(*) FILTER (WHERE last_pymnt_month < issue_month),
           'equal to', 0, 'review' FROM int_population
    UNION ALL
    -- Changes over time
    SELECT 20, 'Largest monthly change in default rate', largest,
           'at most', getvariable('max_default_rate_change'), 'review' FROM month_change
    UNION ALL
    SELECT 21, 'Fields whose missing share jumps between quarters',
           count(*) FILTER (WHERE largest > getvariable('max_missing_change')),
           'equal to', 0, 'review' FROM missing_change
)
SELECT
    check_name,
    value,
    rule,
    limit_value,
    CASE
        WHEN rule IS NULL                                   THEN 'info'
        WHEN rule = 'equal to' AND value = limit_value      THEN 'pass'
        WHEN rule = 'at least' AND value >= limit_value     THEN 'pass'
        WHEN rule = 'at most' AND value <= limit_value      THEN 'pass'
        ELSE severity  -- also reached when value is null, so an empty check never passes
    END AS status
FROM checks
ORDER BY sort_order;
