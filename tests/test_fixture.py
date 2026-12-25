import dataclasses

import pandas as pd
import pytest

from src.config import load_config
from src.fixture import PLANTED, RAW_COLUMNS, build_fixture


@pytest.fixture(scope="module")
def cfg():
    return load_config(sample=True)


@pytest.fixture(scope="module")
def built(cfg, tmp_path_factory):
    path = tmp_path_factory.mktemp("fixture") / "loans.csv"
    summary = build_fixture(cfg, path)
    return path, summary, pd.read_csv(path, dtype=str, keep_default_na=False)


def eligible(raw):
    """Apply the six population filters, separately from the fixture's own counts."""
    steps = {}

    def keep(name, frame, mask):
        steps[name] = int((~mask).sum())
        return frame[mask]

    loans = keep("valid_unique_id", raw, raw["id"].str.isdigit() & ~raw["id"].duplicated())
    loans = keep("term", loans, loans["term"].str.strip() == "36 months")
    loans = keep("individual", loans, loans["application_type"] == "Individual")
    issued = pd.to_datetime(loans["issue_d"], format="%b-%Y")
    loans = keep("issue_window", loans, issued.between("2012-01-01", "2015-09-01"))
    policy = loans["loan_status"].str.startswith("Does not meet the credit policy")
    loans = keep("credit_policy", loans, ~policy)
    before_status = loans
    known = loans["loan_status"].isin(["Fully Paid", "Charged Off", "Default"])
    return keep("known_status", loans, known), steps, before_status


def test_same_seed_gives_identical_bytes(cfg, built, tmp_path):
    build_fixture(cfg, tmp_path / "again.csv")
    assert (tmp_path / "again.csv").read_bytes() == built[0].read_bytes()


def test_different_seed_gives_different_loans(cfg, built, tmp_path):
    other = dataclasses.replace(cfg, values={**cfg.values, "seed": cfg["seed"] + 1})
    build_fixture(other, tmp_path / "other.csv")
    assert (tmp_path / "other.csv").read_bytes() != built[0].read_bytes()


def test_columns_match_the_raw_list(cfg, built):
    assert list(built[2].columns) == RAW_COLUMNS
    source = {*cfg["features"]["numeric"], *cfg["features"]["categorical"]}
    derived = {"loan_to_income", "credit_age_months"}
    assert source - derived <= set(RAW_COLUMNS)


def test_waterfall_matches_the_returned_counts(cfg, built):
    _, summary, raw = built
    loans, steps, _ = eligible(raw)
    assert len(raw) == summary["rows_in"]
    assert steps == summary["removed"]
    assert all(count > 0 for count in steps.values())
    assert len(loans) == summary["rows_out"]
    assert summary["rows_in"] - sum(summary["removed"].values()) == summary["rows_out"]


def test_planted_faults_are_present(built):
    raw = built[2]
    assert raw["id"].str.startswith("Total amount funded").sum() == PLANTED["footer"]
    assert raw.duplicated().sum() == PLANTED["duplicate"]  # exact copies, not just the same ID
    loans = eligible(raw)[0]
    unpaid = loans[loans["last_pymnt_d"] == ""]
    assert len(unpaid) == PLANTED["null_last_payment"]
    assert unpaid["loan_status"].isin(["Charged Off", "Default"]).all()
    assert (unpaid["total_pymnt"].astype(float) == 0).all()


def test_stop_rules_would_not_fire(cfg, built):
    raw = built[2]
    loans, _, before_status = eligible(raw)
    assert loans.groupby("issue_d").size().min() >= 100
    unresolved = ~before_status["loan_status"].isin(["Fully Paid", "Charged Off", "Default"])
    share = unresolved.groupby(before_status["issue_d"]).mean()
    assert share.max() <= cfg["population"]["max_unresolved_share"]

    last_payment = pd.to_datetime(raw["last_pymnt_d"], format="%b-%Y", errors="coerce").max()
    final_due = pd.Timestamp(cfg["population"]["issue_to"]) + pd.DateOffset(months=36)
    gap = cfg["population"]["min_months_after_maturity"]
    assert last_payment >= final_due + pd.DateOffset(months=gap)


def test_payments_add_up(built):
    loans = built[2][lambda d: d["id"].str.isdigit()].drop_duplicates("id")
    parts = ["total_rec_prncp", "total_rec_int", "total_rec_late_fee", "recoveries"]
    money = loans[[*parts, "total_pymnt", "funded_amnt"]].astype(float)
    assert (money >= 0).all().all()
    assert ((money[parts].sum(axis=1) - money["total_pymnt"]).abs() < 0.011).all()
    assert (money["total_rec_prncp"] <= money["funded_amnt"]).all()


def test_text_formats(built):
    loans = built[2][lambda d: d["id"].str.isdigit()]
    assert loans["issue_d"].str.fullmatch(r"[A-Z][a-z]{2}-\d{4}").all()
    assert set(loans["term"]) == {" 36 months", " 60 months"}
    assert loans["int_rate"].str.fullmatch(r"\d+\.\d{2}").all()
    # The real file writes whole numbers as 3600.0
    for name in ("loan_amnt", "annual_inc", "fico_range_low", "open_acc", "mort_acc"):
        assert loans[name].str.fullmatch(r"\d+\.0").all()
    assert (loans["mths_since_last_delinq"] == "").mean() > 0.3


def test_risk_depends_on_the_features(built):
    loans = eligible(built[2])[0]
    default = loans["loan_status"].isin(["Charged Off", "Default"])
    assert 0.10 < default.mean() < 0.25
    fico = loans["fico_range_low"].astype(float)
    assert default[fico < 680].mean() > default[fico > 720].mean() + 0.03
