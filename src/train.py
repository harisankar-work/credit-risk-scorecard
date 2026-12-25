"""M4: fit the scorecard and its rivals on train, calibrate on tune, then freeze them."""

import json

import joblib
import numpy as np
import pandas as pd

from src.benchmarks import fit_boosted, fit_grade
from src.config import Config
from src.db import StopRule, save_tables
from src.features import MODEL_FILE, fit_bins, load_split
from src.metrics import calibration_line, ranking
from src.scorecard import BASE_ROW, Scorecard, fit_logistic, select_features

RIVALS_FILE = "benchmarks.joblib"
CARD_FILE = "model_card.json"
OPENED_FILE = "oot_opened.json"  # written by validate, the first time it reads that split


def _class_weight_test(woe_train, train, woe_tune, tune, alpha: float) -> pd.DataFrame:
    """What balanced class weights do to ranking and to the level of the PDs."""
    rows = []
    for name, weight in (("Champion, no weights", None), ("Balanced class weights", "balanced")):
        pd_ = fit_logistic(woe_train, train.y, alpha, weight).predict_proba(woe_tune)[:, 1]
        found = ranking(tune.y, pd_)
        rows.append(
            {
                "model": name,
                "auc": found["auc"],
                "brier": found["brier"],
                "average_pd": pd_.mean(),
                "default_rate": tune.y.mean(),
                **{f"calibration_{k}": v for k, v in calibration_line(tune.y, pd_).items()},
            }
        )
    return pd.DataFrame(rows)


def points_examples(model: Scorecard) -> pd.DataFrame:
    """Three invented applicants, so the points can be added up by hand.

    They are not real loans. Each takes its riskiest, middle or safest bin on every feature.
    """
    points = model.points()
    start = points.loc[points["feature"] == BASE_ROW, "points"].iloc[0]
    rows = []
    for who, position in (("Riskiest", 0.0), ("Middle", 0.5), ("Safest", 1.0)):
        total, log_odds = start, model.intercept
        rows.append({"applicant": who, "feature": BASE_ROW, "bin": "", "points": start})
        for name, weight in model.coefficients.items():
            table = points[(points["feature"] == name) & (points["loans"] > 0)]
            row = table.sort_values("points").iloc[round(position * (len(table) - 1))]
            total += row["points"]
            log_odds += weight * row["woe"]
            rows.append({"applicant": who, **row[["feature", "bin", "points"]]})
        rows.append({"applicant": who, "feature": "Total", "bin": "", "points": total})
        # The same applicant through the formula instead of the points table.
        pd_ = 1 / (1 + np.exp(-(model.shift + model.slope * log_odds)))
        check = float(model.score_from_pd(pd_))
        rows.append({"applicant": who, "feature": "Score from PD", "bin": "", "points": check})
        rows.append({"applicant": who, "feature": "PD", "bin": "", "points": pd_})
    return pd.DataFrame(rows)


def _check_still_frozen(cfg: Config, fingerprint: str) -> None:
    """After the out-of-time loans have been seen, the model may not change."""
    file = cfg.path("reports") / OPENED_FILE
    if cfg.sample or not file.is_file():
        return
    if json.loads(file.read_text(encoding="utf-8"))["model_fingerprint"] != fingerprint:
        raise StopRule(
            f"This model differs from the one already tested on out-of-time loans. See {file}"
        )


def train(cfg: Config) -> dict:
    """Fit, calibrate and freeze. Return row counts for the manifest."""
    fit, tune = load_split(cfg, "train"), load_split(cfg, "tune")
    settings = cfg["scorecard"]
    bins = fit_bins(cfg, fit.X, fit.y)
    woe_train = pd.DataFrame({name: b.transform(fit.X[name]) for name, b in bins.items()})
    woe_tune = pd.DataFrame({name: b.transform(tune.X[name]) for name, b in bins.items()})
    chosen, log, sizes = select_features(bins, woe_train, fit.y, woe_tune, tune.y, settings)

    line = fit_logistic(woe_train[chosen], fit.y, settings["l2_alpha"])
    scaling = {k: settings[k] for k in ("base_score", "base_odds", "points_to_double_odds")}
    champion = Scorecard(
        bins={name: bins[name] for name in chosen},
        coefficients=dict(zip(chosen, map(float, line.coef_[0]), strict=True)),
        intercept=float(line.intercept_[0]),
        scaling=scaling,
    ).calibrate(tune.X, tune.y)
    if max(champion.coefficients.values()) >= 0:
        raise StopRule("A coefficient has the wrong sign")
    fingerprint = champion.fingerprint()
    _check_still_frozen(cfg, fingerprint)

    grade = fit_grade(fit.info["grade"], fit.y)
    boosted, search = fit_boosted(
        fit, tune, cfg["features"]["categorical"], cfg["xgboost"], cfg["seed"]
    )

    models, reports = cfg.path("models"), cfg.path("reports")
    models.mkdir(parents=True, exist_ok=True)
    weights = pd.Series(champion.coefficients)
    tables = {
        "feature_selection.csv": log,
        "feature_count.csv": sizes,
        "coefficients.csv": pd.DataFrame(
            {
                "feature": chosen,
                "coefficient": weights.to_numpy(),
                "importance": (weights.abs() * woe_train[chosen].std()).to_numpy(),
            }
        ).sort_values("importance", ascending=False),
        "scorecard_points.csv": champion.points(),
        "points_examples.csv": points_examples(champion),
        "class_weight_test.csv": _class_weight_test(
            woe_train[chosen], fit, woe_tune[chosen], tune, settings["l2_alpha"]
        ),
        "xgboost_search.csv": search,
    }
    save_tables(cfg, tables)

    joblib.dump(champion, models / MODEL_FILE)
    joblib.dump({"grade": grade, "boosted": boosted}, models / RIVALS_FILE)
    card = {
        "version": f"scorecard-{fingerprint[:8]}",
        "model_fingerprint": fingerprint,
        "config_hash": cfg.hash,
        "data_source": cfg.data_source,
        "trained_on": [str(date) for date in cfg["splits"]["train"]],
        "calibrated_on": [str(date) for date in cfg["splits"]["tune"]],
        "train_loans": len(fit.y),
        "tune_loans": len(tune.y),
        "train_default_rate": float(fit.y.mean()),
        "tune_default_rate": float(tune.y.mean()),
        "features": chosen,
        "calibration": {"shift": champion.shift, "slope": champion.slope},
    }
    (reports / CARD_FILE).write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")
    return {"train": len(fit.y), "tune": len(tune.y), "features": len(chosen)}
