-- Choose the loans the project studies, and record what each filter removes.

-- The first filter each loan fails, in the order set by docs/DATA_SPEC.md. Null means
-- it passes them all. Unknown values fail: IS DISTINCT FROM and COALESCE treat a null
-- as a failure, where a plain comparison would let it slip through as "unknown".
CREATE OR REPLACE TABLE int_filter_status AS
SELECT
    loan_id,
    CASE
        WHEN term_months IS DISTINCT FROM getvariable('term_months')                 THEN 2
        WHEN LOWER(application_type) IS DISTINCT FROM 'individual'                   THEN 3
        WHEN NOT COALESCE(issue_month BETWEEN getvariable('issue_from')
                                          AND getvariable('issue_to'), false)        THEN 4
        WHEN COALESCE(loan_status LIKE 'Does not meet the credit policy%', false)    THEN 5
        WHEN NOT COALESCE(loan_status IN ('Fully Paid', 'Charged Off', 'Default'), false) THEN 6
    END AS failed_step
FROM stg_loans;

-- One row per loan that passes every filter. The target is lifetime default over the
-- whole 36 months, not default within 12 months.
CREATE OR REPLACE TABLE int_population AS
SELECT
    stg_loans.*,
    CASE WHEN loan_status = 'Fully Paid' THEN 0 ELSE 1 END AS default_flag
FROM stg_loans
JOIN int_filter_status USING (loan_id)
WHERE failed_step IS NULL;

-- Rows in, rows removed by each filter, rows left. rows_left is worked out by
-- subtraction, so comparing its last value with int_population is a real check.
CREATE OR REPLACE TABLE rpt_waterfall AS
WITH steps(step, filter) AS (
    VALUES
        (0, 'Rows in the source file'),
        (1, 'Valid, unique loan ID'),
        (2, 'Term is 36 months'),
        (3, 'Individual application'),
        (4, 'Issued inside the study window'),
        (5, 'Meets the credit policy'),
        (6, 'Final status is known')
),
removed AS (
    SELECT 1 AS step,
           (SELECT count(*) FROM raw_loans) - (SELECT count(*) FROM stg_loans) AS rows_removed
    UNION ALL
    SELECT failed_step, count(*) FROM int_filter_status WHERE failed_step IS NOT NULL GROUP BY 1
)
SELECT
    step,
    filter,
    COALESCE(rows_removed, 0)::BIGINT AS rows_removed,
    ((SELECT count(*) FROM raw_loans)
        - SUM(COALESCE(rows_removed, 0)) OVER (ORDER BY step))::BIGINT AS rows_left
FROM steps
LEFT JOIN removed USING (step)
ORDER BY step;
