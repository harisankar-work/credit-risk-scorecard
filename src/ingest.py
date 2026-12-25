"""M1: load the raw loans, choose the population and check the data."""

import duckdb

from src.config import Config
from src.db import StopRule, connect, run_sql

# Raw source columns the project needs, grouped as in docs/DATA_SPEC.md.
RAW_COLUMNS = [
    # Identity and population filters
    "id", "issue_d", "term", "loan_status", "application_type",
    # Allowed features, before the two derived ones are calculated
    "loan_amnt", "purpose", "annual_inc", "emp_length", "home_ownership",
    "verification_status", "fico_range_low", "dti", "revol_bal", "revol_util", "bc_util",
    "tot_cur_bal", "total_bc_limit", "earliest_cr_line", "open_acc", "total_acc", "mort_acc",
    "inq_last_6mths", "acc_open_past_24mths", "mths_since_recent_inq", "delinq_2yrs",
    "pub_rec", "mths_since_last_delinq", "percent_bc_gt_75",
    # Comparison only
    "grade", "sub_grade", "int_rate", "installment",
    # Outcomes, for loss work
    "funded_amnt", "total_pymnt", "total_rec_prncp", "total_rec_int", "total_rec_late_fee",
    "recoveries", "collection_recovery_fee", "last_pymnt_d",
]  # fmt: skip

# Table in the database: file in reports/tables/
REPORTS = {
    "rpt_waterfall": "population_waterfall.csv",
    "rpt_cast_check": "cast_check.csv",
    "rpt_issue_month": "issue_month_quality.csv",
    "rpt_missing": "missing_by_quarter.csv",
    "rpt_data_quality": "data_quality.csv",
}


def _check_columns(con: duckdb.DuckDBPyConnection, raw_file: str) -> None:
    query = "DESCRIBE SELECT * FROM read_csv(?, all_varchar = true, header = true)"
    found = {row[0] for row in con.execute(query, [raw_file]).fetchall()}
    missing = [name for name in RAW_COLUMNS if name not in found]
    if missing:
        raise StopRule(f"The raw file lacks columns the project needs: {', '.join(missing)}")


def ingest(cfg: Config) -> dict:
    """Build the loan tables and quality reports. Return row counts for the manifest."""
    raw_file = cfg.path("raw_file").as_posix()
    variables = {"raw_file": raw_file, **cfg["population"], **cfg["quality"]}
    with connect(cfg) as con:
        _check_columns(con, raw_file)
        for name in ("01_staging.sql", "02_population.sql", "05_data_quality.sql"):
            run_sql(con, name, variables)

        folder = cfg.path("reports") / "tables"
        folder.mkdir(parents=True, exist_ok=True)
        for table, file in REPORTS.items():
            rows = con.execute(f"SELECT * FROM {table}").df()
            rows.to_csv(folder / file, index=False, lineterminator="\n")

        waterfall = con.execute(
            "SELECT step, rows_removed, rows_left FROM rpt_waterfall"
        ).fetchall()
        broken = con.execute(
            "SELECT check_name, value FROM rpt_data_quality WHERE status = 'stop'"
        ).fetchall()
    # The reports are written first, so there is evidence to look at when a rule stops the run.
    if broken:
        found = "; ".join(f"{name}: {value}" for name, value in broken)
        raise StopRule(f"{found}. See {folder / REPORTS['rpt_data_quality']}")
    return {
        "rows_in": waterfall[0][2],
        "removed_by_step": {str(step): int(removed) for step, removed, _ in waterfall[1:]},
        "rows_out": int(waterfall[-1][2]),
    }
