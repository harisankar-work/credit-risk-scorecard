import dataclasses
import json

import joblib
import numpy as np
import pandas as pd
import pytest

from src.binning import fit_numeric
from src.config import load_config
from src.db import StopRule
from src.features import MODEL_FILE, features, load_split
from src.fixture import build_fixture
from src.ingest import ingest
from src.metrics import ranking
from src.scorecard import BASE_ROW, Scorecard, select_features
from src.train import CARD_FILE, OPENED_FILE, RIVALS_FILE, train


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    cfg = dataclasses.replace(load_config(sample=True), root=tmp_path_factory.mktemp("train"))
    build_fixture(cfg, cfg.path("raw_file"))
    ingest(cfg)
    features(cfg)
    train(cfg)
    return cfg, joblib.load(cfg.path("models") / MODEL_FILE), load_split(cfg, "tune")


def table(cfg, name):
    return pd.read_csv(cfg.path("reports") / "tables" / name)


def test_every_coefficient_is_negative(built):
    assert max(built[1].coefficients.values()) < 0


def test_points_add_up_to_the_score(built):
    _, model, tune = built
    points = model.points()
    total = np.full(len(tune.y), points.loc[points["feature"] == BASE_ROW, "points"].iloc[0])
    for name in model.features:
        per_bin = points.loc[points["feature"] == name, "points"].to_numpy()
        total += per_bin[model.bins[name].assign(tune.X[name])]
    assert total == pytest.approx(model.score(tune.X))


def test_score_scale(built):
    model = built[1]
    assert model.score_from_pd(np.array([1 / 21, 1 / 41])) == pytest.approx([600, 640])


def test_three_examples_agree_with_the_formula(built):
    rows = table(built[0], "points_examples.csv")
    for _, one in rows.groupby("applicant"):
        one = one.set_index("feature")["points"]
        assert one["Total"] == pytest.approx(one["Score from PD"])
        parts = one.drop(["Total", "Score from PD", "PD"])
        assert parts.sum() == pytest.approx(one["Total"])


def test_calibrated_pd_matches_the_tune_default_rate(built):
    _, model, tune = built
    assert model.predict(tune.X).mean() == pytest.approx(tune.y.mean(), abs=1e-4)
    order = ranking(tune.y, model.predict(tune.X))["auc"]
    assert order == pytest.approx(ranking(tune.y, model.predict(tune.X, calibrated=False))["auc"])


def test_class_weights_inflate_the_pd(built):
    rows = table(built[0], "class_weight_test.csv").set_index("model")
    champion, weighted = rows.iloc[0], rows.iloc[1]
    assert weighted["average_pd"] > 2 * champion["average_pd"]


def test_frozen_files_describe_the_model(built):
    cfg, model, tune = built
    card = json.loads((cfg.path("reports") / CARD_FILE).read_text(encoding="utf-8"))
    assert card["model_fingerprint"] == model.fingerprint()
    assert card["config_hash"] == cfg.hash
    assert card["features"] == model.features
    rivals = joblib.load(cfg.path("models") / RIVALS_FILE)
    assert rivals["grade"].predict(pd.Series(["A", "?"]))[1] == rivals["grade"].overall
    for pds in (rivals["boosted"].predict(tune.X), rivals["grade"].predict(tune.info["grade"])):
        assert ((pds > 0) & (pds < 1)).all()


def test_model_cannot_change_after_out_of_time_loans_are_opened(built):
    real = dataclasses.replace(built[0], sample=False)
    marker = real.path("reports") / OPENED_FILE
    try:
        marker.write_text(json.dumps({"model_fingerprint": built[1].fingerprint()}), "utf-8")
        train(real)  # the same model is fine
        marker.write_text(json.dumps({"model_fingerprint": "another"}), "utf-8")
        with pytest.raises(StopRule, match="already tested"):
            train(real)
    finally:
        marker.unlink()


def test_fingerprint_follows_the_model(built):
    model = built[1]
    changed = {**model.coefficients, model.features[0]: -9.0}
    assert dataclasses.replace(model, coefficients=changed).fingerprint() != model.fingerprint()
    assert isinstance(model, Scorecard)


def test_selection_rules_drop_weak_and_related_features():
    rng = np.random.default_rng(5)
    n = 20_000
    strong, other = rng.normal(size=n), rng.normal(size=n)
    X = pd.DataFrame({
        "strong": strong, "copy": strong + rng.normal(0, 0.1, n), "other": other,
        "noise": rng.normal(size=n),
    })  # fmt: skip
    y = pd.Series((rng.random(n) < 1 / (1 + np.exp(2 - strong - 0.7 * other))).astype(int))
    settings = {
        **load_config().values["scorecard"], "min_features": 1, "auc_tolerance": 0.0001,
    }  # fmt: skip
    bins = {name: fit_numeric(X[name], y, settings) for name in X}
    woe = pd.DataFrame({name: b.transform(X[name]) for name, b in bins.items()})
    chosen, log, _ = select_features(bins, woe, y, woe, y, settings)
    why = log.set_index("feature")["decision"]
    assert set(chosen) == {"strong", "other"}
    assert why["noise"].startswith("IV")
    assert why["copy"].startswith("Correlation")
