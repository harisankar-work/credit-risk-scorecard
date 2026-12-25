"""The whole pipeline on synthetic loans, run once and then checked from several sides."""

import json
import shutil

import numpy as np
import pandas as pd
import pytest

from src import run as runner
from src.config import CONFIG_FILE, PROJECT_ROOT, load_config
from src.db import StopRule
from src.export import DICTIONARY
from src.features import MODEL_FILE, load_outcomes
from src.loss import portfolio
from src.validate import check_alarm, load_models


@pytest.fixture(scope="module")
def cfg(tmp_path_factory):
    root = tmp_path_factory.mktemp("pipeline")
    (root / "config").mkdir()
    shutil.copy(PROJECT_ROOT / CONFIG_FILE, root / CONFIG_FILE)
    assert runner.run("all", sample=True, root=root) == runner.EXIT_OK
    return load_config(root, sample=True)


def table(cfg, name, folder="tables"):
    return pd.read_csv(cfg.path("reports") / folder / f"{name}.csv")


def test_every_stage_is_recorded(cfg):
    manifest = json.loads((cfg.path("reports") / "run_manifest.json").read_text("utf-8"))
    assert manifest["status"] == "ok"
    assert list(manifest["row_counts"]) == ["fixture", *runner.MILESTONES]


def test_nothing_is_written_outside_sample(cfg):
    assert {path.name for path in cfg.root.iterdir()} == {"config", "sample"}


def test_metrics_cover_every_model_and_two_splits(cfg):
    rows = table(cfg, "model_metrics")
    assert set(rows["split"]) == {"tune", "oot"}
    assert rows["model"].nunique() == 7  # four models and three differences
    auc = rows[(rows["metric"] == "auc") & ~rows["model"].str.contains("minus")]
    assert auc["value"].between(0.5, 0.8).all()


def test_shuffled_target_has_no_ranking_power(cfg):
    rows = table(cfg, "sensitivity").set_index("measure")["value"]
    assert rows["Average OOT AUC"] == pytest.approx(0.5, abs=0.06)


def test_ecl_totals_agree_everywhere(cfg):
    total = table(cfg, "ecl_summary").set_index("measure")["amount"]
    for name in ("ecl_by_band", "ecl_by_purpose"):
        assert table(cfg, name)[total.index].sum().to_numpy() == pytest.approx(total.to_numpy())
    assert total["ecl_12m_base"] < total["ecl_life_base"]
    assert total["ecl_life_base"] < total["ecl_life_mild"] < total["ecl_life_severe"]
    weights = {name: s["weight"] for name, s in cfg["loss"]["scenarios"].items()}
    weighted = sum(w * total[f"ecl_life_{name}"] for name, w in weights.items())
    assert total["ecl_life_weighted"] == pytest.approx(weighted)


def test_riskier_bands_have_higher_pds(cfg):
    assert table(cfg, "ecl_by_band")["average_pd"].is_monotonic_decreasing


def test_power_bi_tables(cfg):
    facts = table(cfg, "fact_portfolio", "powerbi")
    keys = ["quarter_key", "band_key", "purpose_key"]
    assert not facts.duplicated(keys).any()
    for key, dim in zip(keys, ("dim_quarter", "dim_band", "dim_purpose"), strict=True):
        known = table(cfg, dim, "powerbi")[key]
        assert known.is_unique
        assert set(facts[key]) <= set(known)
    small = facts[facts["loans"] < cfg["export"]["min_cell_loans"]]
    assert set(small["purpose_key"]) <= {"other"}
    match = table(cfg, "powerbi_reconciliation")
    assert np.allclose(match["from_reports"], match["from_powerbi_tables"])
    assert set(table(cfg, "data_dictionary", "powerbi")["column"]) <= set(DICTIONARY)


def test_no_report_has_loan_rows(cfg):
    for file in cfg.path("reports").rglob("*.csv"):
        rows = pd.read_csv(file)
        assert "loan_id" not in rows.columns
        assert len(rows) < 1500, file.name


def test_vintage_curves_cover_every_quarter_after_validation(cfg):
    assert table(cfg, "fact_vintage", "powerbi")["quarter_key"].nunique() == 15
    assert table(cfg, "vintage_curves")["issue_quarter"].nunique() == 10


def test_portfolio_loss_matches_the_outcome_fields(cfg):
    rows = portfolio(cfg, "tune")
    assert (rows["realised_loss"] <= rows["realised_ead"] + 1e-9).all()
    assert (rows.loc[rows["default_flag"] == 0, "realised_loss"] == 0).all()
    assert rows["realised_loss"].sum() > 0

    # Work both amounts out again from the outcome fields, without the project's own functions.
    paid = load_outcomes(cfg, "tune")
    recovered = paid["recoveries"] - paid["collection_recovery_fee"]
    unpaid = paid["funded_amnt"] - paid["total_rec_prncp"]
    loss = (unpaid - recovered).clip(lower=0).where(rows["default_flag"] == 1, 0)
    assert rows["realised_loss"].to_numpy() == pytest.approx(np.minimum(loss, unpaid).to_numpy())
    parts = paid[["total_rec_prncp", "total_rec_int", "total_rec_late_fee"]].sum(axis=1)
    earned = parts + recovered - paid["funded_amnt"]
    assert rows["net_return"].to_numpy() == pytest.approx(earned.to_numpy(), abs=0.05)


def test_a_model_that_ranks_too_well_raises_the_leakage_alarm(cfg):
    limit = cfg["validation"]["leakage_alarm_auc"]
    found = table(cfg, "model_metrics")
    check_alarm(found, limit)
    leaky = found.assign(value=found["value"].where(found["metric"] != "auc", limit + 0.01))
    with pytest.raises(StopRule, match="leakage alarm"):
        check_alarm(leaky, limit)


def test_a_swapped_model_file_is_noticed(cfg):
    card = cfg.path("reports") / "model_card.json"
    original = card.read_text("utf-8")
    assert (cfg.path("models") / MODEL_FILE).is_file()
    try:
        card.write_text(json.dumps({"model_fingerprint": "other"}), "utf-8")
        with pytest.raises(StopRule, match="model card"):
            load_models(cfg)
    finally:
        card.write_text(original, "utf-8")
