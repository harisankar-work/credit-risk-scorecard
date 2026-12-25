import dataclasses

import pandas as pd
import pytest

from src.config import load_config
from src.db import StopRule, connect
from src.features import (
    INFO_COLUMNS,
    MODEL_FILE,
    OutOfTimeLocked,
    _check_leakage,
    feature_names,
    features,
    load_outcomes,
    load_split,
)
from src.fixture import build_fixture
from src.ingest import ingest

# Copied by hand from "Allowed features" in docs/DATA_SPEC.md, not read from the config.
ALLOW_LIST = {
    "loan_amnt", "purpose", "annual_inc", "emp_length", "home_ownership", "verification_status",
    "fico_range_low", "dti", "revol_bal", "revol_util", "bc_util", "tot_cur_bal",
    "total_bc_limit", "open_acc", "total_acc", "mort_acc", "inq_last_6mths",
    "acc_open_past_24mths", "mths_since_recent_inq", "delinq_2yrs", "pub_rec",
    "mths_since_last_delinq", "percent_bc_gt_75", "loan_to_income", "credit_age_months",
}  # fmt: skip


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    cfg = dataclasses.replace(load_config(sample=True), root=tmp_path_factory.mktemp("features"))
    build_fixture(cfg, cfg.path("raw_file"))
    ingest(cfg)
    return cfg, features(cfg)


def test_feature_list_equals_the_allow_list(built):
    names = feature_names(built[0])
    assert len(names) == len(set(names))
    assert set(names) == ALLOW_LIST


def test_model_table_has_no_outcome_columns(built):
    with connect(built[0]) as con:
        model = {row[0] for row in con.execute("DESCRIBE mart_model").fetchall()}
        outcomes = {row[0] for row in con.execute("DESCRIBE mart_outcomes").fetchall()}
    assert model & outcomes == {"loan_id"}
    assert model == ALLOW_LIST | {*INFO_COLUMNS, "default_flag"}


def test_splits_do_not_overlap_and_follow_the_config(built):
    cfg = built[0]
    with connect(cfg) as con:
        rows = con.execute("SELECT loan_id, split, issue_month FROM mart_model").df()
        query = "SELECT count(*) FROM int_population WHERE issue_month >= ?"
        (expected,) = con.execute(query, [cfg["splits"]["train"][0]]).fetchone()
    assert rows["loan_id"].is_unique
    assert len(rows) == expected
    for split, (start, end) in cfg["splits"].items():
        months = rows.loc[rows["split"] == split, "issue_month"]
        assert (months.min(), months.max()) == (pd.Timestamp(start), pd.Timestamp(end))


def test_out_of_time_loans_stay_locked(built):
    cfg = built[0]
    for load in (load_split, load_outcomes):
        with pytest.raises(OutOfTimeLocked, match="allow_oot"):
            load(cfg, "oot")
        with pytest.raises(OutOfTimeLocked, match="Freeze"):
            load(cfg, "oot", allow_oot=True)
    model = cfg.path("models") / MODEL_FILE
    model.parent.mkdir(parents=True)
    model.touch()
    try:
        assert len(load_split(cfg, "oot", allow_oot=True).y) == built[1]["oot"]
    finally:
        model.unlink()


def test_outcomes_line_up_with_features(built):
    split, outcomes = load_split(built[0], "tune"), load_outcomes(built[0], "tune")
    assert outcomes["loan_id"].tolist() == split.info["loan_id"].tolist()
    assert (outcomes["realised_ead"].notna() == (split.y == 1)).all()


def test_derived_features(built):
    cfg = built[0]
    with connect(cfg) as con:
        rows = con.execute("""
            SELECT m.*, date_diff('month', p.earliest_cr_month, p.issue_month) AS age
            FROM mart_model m JOIN int_population p USING (loan_id)""").df()
    assert (rows["loan_to_income"] == rows["loan_amnt"] / rows["annual_inc"]).all()
    assert (rows["credit_age_months"] == rows["age"]).all()


def test_reports_use_train_only(built):
    cfg, counts = built
    detail = pd.read_csv(cfg.path("reports") / "tables" / "feature_bins.csv")
    assert (detail.groupby("feature")["loans"].sum() == counts["train"]).all()
    assert set(detail["feature"]) == ALLOW_LIST


def test_an_extra_column_stops_the_stage(built):
    with connect(built[0]) as con:
        con.execute("BEGIN")
        con.execute("ALTER TABLE mart_model ADD COLUMN recoveries DOUBLE")
        with pytest.raises(StopRule, match="recoveries"):
            _check_leakage(con, built[0])
        con.execute("ROLLBACK")
