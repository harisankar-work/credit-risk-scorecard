import copy
import dataclasses

import duckdb
import pandas as pd
import pytest

from src.config import load_config
from src.db import StopRule, connect
from src.fixture import PLANTED, build_fixture
from src.ingest import RAW_COLUMNS, REPORTS, ingest


def changed(cfg, **sections):
    """A copy of the config with some settings replaced."""
    values = copy.deepcopy(cfg.values)
    for section, settings in sections.items():
        values[section].update(settings)
    return dataclasses.replace(cfg, values=values)


def report(cfg, table):
    return pd.read_csv(cfg.path("reports") / "tables" / REPORTS[table])


def quality(cfg):
    return report(cfg, "rpt_data_quality").set_index("check_name")


def edit_raw(cfg, change):
    path = cfg.path("raw_file")
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    change(raw).to_csv(path, index=False, lineterminator="\n")


def first_base_loan(raw):
    """Row number of a loan that passes every filter and appears once."""
    good = (
        (raw["term"] == " 36 months")
        & (raw["application_type"] == "Individual")
        & (raw["loan_status"] == "Fully Paid")
        & ~raw["id"].duplicated(keep=False)
    )
    return good.idxmax()


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    """The synthetic loans, loaded once. Tests using this must not change it."""
    cfg = dataclasses.replace(load_config(sample=True), root=tmp_path_factory.mktemp("ingest"))
    summary = build_fixture(cfg, cfg.path("raw_file"))
    return cfg, summary, ingest(cfg)


@pytest.fixture
def fresh(tmp_path):
    cfg = dataclasses.replace(load_config(sample=True), root=tmp_path)
    build_fixture(cfg, cfg.path("raw_file"))
    return cfg


def test_waterfall_matches_the_planted_answers(loaded):
    cfg, summary, counts = loaded
    assert counts["rows_in"] == summary["rows_in"]
    assert list(counts["removed_by_step"].values()) == list(summary["removed"].values())
    assert counts["rows_out"] == summary["rows_out"]
    with connect(cfg) as con:
        (rows,) = con.execute("SELECT count(*) FROM int_population").fetchone()
    assert rows == summary["rows_out"]


def test_tables_have_one_row_per_loan(loaded):
    with connect(loaded[0]) as con:
        for table in ("stg_loans", "int_population"):
            query = f"SELECT count(*), count(DISTINCT loan_id) FROM {table}"
            rows, ids = con.execute(query).fetchone()
            assert rows == ids


def test_values_are_converted_correctly(loaded):
    cfg = loaded[0]
    raw = pd.read_csv(cfg.path("raw_file"), dtype=str).drop_duplicates("id")
    raw = raw[raw["id"].str.isdigit()].astype({"id": int}).set_index("id").sort_index()
    with connect(cfg) as con:
        staged = con.execute("SELECT * FROM stg_loans ORDER BY loan_id").df().set_index("loan_id")
    assert staged["int_rate_pct"].tolist() == raw["int_rate"].astype(float).tolist()
    assert staged["revol_util"].tolist() == raw["revol_util"].astype(float).tolist()
    assert staged["total_pymnt"].tolist() == raw["total_pymnt"].astype(float).tolist()
    months = pd.to_datetime(raw["issue_d"], format="%b-%Y")
    assert (staged["issue_month"] == months).all()
    assert set(staged["term_months"]) == {36, 60}
    field = "mths_since_last_delinq"
    assert staged[field].isna().sum() == raw[field].isna().sum()


def test_target_is_one_only_for_defaulted_loans(loaded):
    with connect(loaded[0]) as con:
        query = "SELECT DISTINCT loan_status, default_flag FROM int_population"
        rows = con.execute(query).fetchall()
    assert set(rows) == {("Fully Paid", 0), ("Charged Off", 1), ("Default", 1)}


def test_clean_data_passes_every_stop_rule(loaded):
    checks = quality(loaded[0])
    assert "stop" not in set(checks["status"])
    assert checks.loc["Months from last maturity to the snapshot", "value"] == 6
    assert checks.loc["Rows without a valid loan ID", "value"] == PLANTED["footer"]
    assert checks.loc["Extra copies of a loan ID", "value"] == PLANTED["duplicate"]
    assert checks.loc["Repeated loan IDs whose copies differ", "status"] == "pass"
    assert checks.loc["Values that could not be converted", "value"] == 0
    assert checks.loc["Share of loans whose payments add up", "value"] == 1


def test_recoveries_are_counted_outside_principal(loaded):
    checks = quality(loaded[0])["value"]
    name = "Share of recovered loans that add up"
    assert checks[f"{name} with recoveries counted separately"] == 1
    assert checks[f"{name} without counting recoveries"] == 0


def test_every_source_column_is_in_the_cast_report(loaded):
    casts = report(loaded[0], "rpt_cast_check")
    assert set(casts["raw_field"]) == set(RAW_COLUMNS)
    assert casts.notna().all().all()


def test_monthly_report_adds_up(loaded):
    cfg, summary, _ = loaded
    months = report(cfg, "rpt_issue_month")
    assert len(months) == 45
    assert months["loans"].sum() == summary["rows_out"]
    assert months["unresolved"].sum() == PLANTED["unresolved"]
    assert (months["loans"] + months["unresolved"] == months["loans_before_status_filter"]).all()


def test_rerunning_gives_the_same_answer(loaded):
    assert ingest(loaded[0]) == loaded[2]


def test_unreadable_values_are_counted(fresh):
    def break_two(raw):
        row = first_base_loan(raw)
        raw.loc[row, ["annual_inc", "earliest_cr_line"]] = ["lots", "sometime"]
        return raw

    edit_raw(fresh, break_two)
    ingest(fresh)
    failures = report(fresh, "rpt_cast_check").set_index("raw_field")["cast_failures"]
    assert failures[failures > 0].to_dict() == {"annual_inc": 1, "earliest_cr_line": 1}
    check = quality(fresh).loc["Values that could not be converted"]
    assert (check["value"], check["status"]) == (2, "review")


def test_other_number_formats_are_still_read(fresh):
    # The spec expected percent signs. The file has none, but it does have exponents.
    def reformat(raw):
        row = first_base_loan(raw)
        raw.loc[row, ["int_rate", "total_rec_late_fee"]] = [" 13.99%", "9.0e-09"]
        return raw.assign(chosen=raw.index == row).sort_values("chosen").drop(columns="chosen")

    edit_raw(fresh, reformat)
    ingest(fresh)
    with connect(fresh) as con:
        query = "SELECT int_rate_pct, total_rec_late_fee FROM stg_loans ORDER BY source_row DESC"
        assert con.execute(query).fetchone() == (13.99, 9e-9)


def test_copies_of_a_loan_that_disagree_are_flagged(fresh):
    def add_conflict(raw):
        extra = raw.loc[[first_base_loan(raw)]].assign(annual_inc="1")
        return pd.concat([raw, extra], ignore_index=True)

    edit_raw(fresh, add_conflict)
    ingest(fresh)
    assert quality(fresh).loc["Repeated loan IDs whose copies differ", "value"] == 1


def test_loans_with_unknown_filter_fields_are_removed(fresh):
    before = ingest(fresh)

    def blank(raw):
        good = raw.index[
            (raw["term"] == " 36 months")
            & (raw["loan_status"] == "Fully Paid")
            & (raw["application_type"] == "Individual")
            & ~raw["id"].duplicated(keep=False)
        ]
        fields = ["term", "application_type", "issue_d", "loan_status"]
        for row, field in zip(good, fields, strict=False):
            raw.loc[row, field] = ""
        return raw

    edit_raw(fresh, blank)
    after = ingest(changed(fresh, population={"max_unresolved_share": 0.05}))
    removed = {
        step: after["removed_by_step"][step] - count
        for step, count in before["removed_by_step"].items()
    }
    assert removed == {"1": 0, "2": 1, "3": 1, "4": 1, "5": 0, "6": 1}


def test_too_many_unresolved_loans_stop_the_run(fresh):
    strict = changed(fresh, population={"max_unresolved_share": 0.001})
    with pytest.raises(StopRule, match="Highest unresolved share"):
        ingest(strict)
    assert quality(strict).loc["Highest unresolved share in an issue month", "status"] == "stop"


def test_a_snapshot_too_soon_after_maturity_stops_the_run(fresh):
    with pytest.raises(StopRule, match="Months from last maturity to the snapshot: 6"):
        ingest(changed(fresh, population={"min_months_after_maturity": 7}))


def test_missing_columns_stop_the_run(fresh):
    edit_raw(fresh, lambda raw: raw.drop(columns=["dti", "recoveries"]))
    with pytest.raises(StopRule, match="dti, recoveries"):
        ingest(fresh)


def test_odd_values_are_reported_and_kept(fresh):
    before = ingest(fresh)

    def make_odd(raw):
        raw.loc[first_base_loan(raw), ["annual_inc", "dti", "revol_util"]] = ["0", "999", "150%"]
        return raw

    edit_raw(fresh, make_odd)
    assert ingest(fresh) == before
    checks = quality(fresh)["value"]
    assert checks["Income of zero or less"] == 1
    assert checks["Debt-to-income below 0 or above the review limit"] == 1
    assert checks["Revolving utilisation below 0 or above the review limit"] == 1


def test_a_field_that_starts_partway_through_is_flagged(fresh):
    def blank_early(raw):
        early = raw["issue_d"].str.endswith("2012")
        raw.loc[early, "tot_cur_bal"] = ""
        return raw

    edit_raw(fresh, blank_early)
    ingest(fresh)
    assert quality(fresh).loc["Fields whose missing share jumps between quarters", "value"] == 1
    missing = report(fresh, "rpt_missing").query("field == 'tot_cur_bal'")
    assert missing["missing_share"].tolist()[:5] == [1, 1, 1, 1, 0]


def test_database_uses_the_configured_limits(loaded):
    with connect(loaded[0]) as con:
        assert con.execute("SELECT current_setting('threads')").fetchone()[0] == 4
        assert isinstance(con, duckdb.DuckDBPyConnection)
