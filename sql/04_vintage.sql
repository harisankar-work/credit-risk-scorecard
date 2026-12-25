-- How defaults build up as loans age, and how default varies by grade and issue quarter.
-- Loans in the out-of-time period are left out. Their results stay locked until M5.

-- One row per loan, with its estimated default month. There is no monthly payment
-- history: the next instalment is missed one month after the last payment, and the loan
-- is 90 days late three months after that. A null last payment date means nothing was paid.
CREATE OR REPLACE TABLE int_vintage AS
SELECT
    loan_id,
    issue_month,
    date_trunc('quarter', issue_month)::DATE AS issue_quarter,
    grade,
    loan_amnt,
    int_rate_pct,
    default_flag,
    CASE WHEN default_flag = 1 THEN
        COALESCE(date_diff('month', issue_month, last_pymnt_month), 0)
            + getvariable('months_from_last_payment_to_default')
    END AS default_month
FROM int_population
WHERE issue_month <= getvariable('vintage_to');

-- Cumulative default rate by issue quarter and months on book. Every quarter gets every
-- month, including months without a default, so the curves have no gaps. The axis runs
-- past the 36-month term, because some borrowers pay late before they default.
CREATE OR REPLACE TABLE rpt_vintage AS
WITH cohorts AS (
    SELECT issue_quarter, count(*) AS cohort_loans FROM int_vintage GROUP BY ALL
),
months AS (
    SELECT unnest(generate_series(
        0, (SELECT greatest(max(default_month), getvariable('term_months')) FROM int_vintage)
    )) AS months_on_book
),
monthly AS (
    SELECT issue_quarter, default_month AS months_on_book, count(*) AS defaults
    FROM int_vintage
    WHERE default_flag = 1
    GROUP BY ALL
),
running AS (
    SELECT
        issue_quarter,
        months_on_book,
        cohort_loans,
        COALESCE(defaults, 0) AS defaults,
        SUM(COALESCE(defaults, 0)) OVER (
            PARTITION BY issue_quarter ORDER BY months_on_book
        )::BIGINT AS cumulative_defaults
    FROM cohorts
    CROSS JOIN months
    LEFT JOIN monthly USING (issue_quarter, months_on_book)
)
SELECT *, cumulative_defaults / cohort_loans AS cumulative_default_rate
FROM running
ORDER BY issue_quarter, months_on_book;

-- When defaults happen, as a share of all defaults. Train only, because M6 uses this
-- curve to spread expected loss over time.
CREATE OR REPLACE TABLE rpt_default_timing AS
WITH train AS (
    SELECT default_month
    FROM int_vintage
    WHERE default_flag = 1
      AND issue_month BETWEEN getvariable('train_from') AND getvariable('train_to')
),
monthly AS (
    SELECT months_on_book, count(default_month) AS defaults
    FROM (SELECT DISTINCT months_on_book FROM rpt_vintage)
    LEFT JOIN train ON default_month = months_on_book
    GROUP BY ALL
)
SELECT
    months_on_book,
    defaults,
    defaults / SUM(defaults) OVER ()                               AS share_of_defaults,
    SUM(defaults) OVER (ORDER BY months_on_book) / SUM(defaults) OVER () AS cumulative_share
FROM monthly
ORDER BY months_on_book;

-- Default rate, volume and average interest rate for each grade, each quarter, each
-- pair of the two, and overall. "All" marks a total. Averages count every loan equally.
CREATE OR REPLACE TABLE rpt_grade_quarter AS
SELECT
    CASE WHEN GROUPING(issue_quarter) = 1 THEN 'All'
         ELSE strftime(issue_quarter, '%Y-%m-%d') END AS issue_quarter,
    CASE WHEN GROUPING(grade) = 1 THEN 'All' ELSE grade END AS grade,
    count(*)                  AS loans,
    SUM(loan_amnt)::BIGINT    AS loan_amount,
    SUM(default_flag)::BIGINT AS defaults,
    AVG(default_flag)         AS default_rate,
    AVG(int_rate_pct)         AS average_interest_rate_pct
FROM int_vintage
GROUP BY CUBE (issue_quarter, grade)
ORDER BY ALL;

-- The two rules a vintage curve must meet. The default rate comes straight from
-- int_population, not from the curve, so comparing the two is a real check.
CREATE OR REPLACE TABLE rpt_vintage_check AS
WITH steps AS (
    SELECT *,
           cumulative_defaults - lag(cumulative_defaults) OVER (
               PARTITION BY issue_quarter ORDER BY months_on_book
           ) AS change
    FROM rpt_vintage
),
curves AS (
    SELECT
        issue_quarter,
        arg_max(cumulative_default_rate, months_on_book) AS final_point,
        count(*) FILTER (WHERE change < 0)               AS falls
    FROM steps
    GROUP BY ALL
),
actual AS (
    SELECT
        date_trunc('quarter', issue_month)::DATE AS issue_quarter,
        count(*)                                 AS loans,
        AVG(default_flag)                        AS default_rate
    FROM int_population
    WHERE issue_month <= getvariable('vintage_to')
    GROUP BY ALL
)
SELECT
    issue_quarter,
    loans,
    default_rate,
    final_point,
    falls,
    CASE WHEN falls = 0 AND abs(final_point - default_rate) < 1e-12
         THEN 'pass' ELSE 'stop' END AS status
FROM actual
LEFT JOIN curves USING (issue_quarter)
ORDER BY issue_quarter;
