import numpy as np
import pytest
from sklearn.metrics import brier_score_loss, roc_auc_score, roc_curve

from src.metrics import bootstrap, by_group, calibration_line, equal_groups, psi, ranking


def test_ranking_matches_a_hand_worked_example():
    # Bad loans at 0.8 and 0.4, good at 0.5 and 0.2. Three of the four pairs are in order.
    found = ranking([1, 0, 1, 0], [0.8, 0.5, 0.4, 0.2])
    assert found["auc"] == 0.75
    assert found["gini"] == 0.5
    assert found["ks"] == 0.5
    assert found["brier"] == pytest.approx((0.04 + 0.25 + 0.36 + 0.04) / 4)


def test_ties_count_half():
    assert ranking([1, 0], [0.3, 0.3])["auc"] == 0.5


@pytest.mark.parametrize("decimals", [1, 6])
def test_ranking_agrees_with_scikit_learn(decimals):
    rng = np.random.default_rng(1)
    pd_ = np.clip(rng.beta(2, 8, 3000), 0.01, 0.99).round(decimals).clip(0.01, 0.99)
    y = (rng.random(3000) < pd_).astype(int)
    found = ranking(y, pd_)
    false, true, _ = roc_curve(y, pd_)
    assert found["auc"] == pytest.approx(roc_auc_score(y, pd_))
    assert found["ks"] == pytest.approx((true - false).max())
    assert found["brier"] == pytest.approx(brier_score_loss(y, pd_))


def test_bootstrap_interval_covers_the_value_and_compares_models():
    rng = np.random.default_rng(2)
    pd_ = rng.beta(2, 8, 4000)
    y = (rng.random(4000) < pd_).astype(int)
    table = bootstrap(y, {"good": pd_, "noise": rng.random(4000)}, samples=200, seed=3)
    # KS is a maximum, so resampling pushes it up when a model has no signal. Check "good" only.
    good = table[table["model"] == "good"]
    assert ((good["ci_low"] <= good["value"]) & (good["value"] <= good["ci_high"])).all()
    gap = table[(table["model"] == "good minus noise") & (table["metric"] == "auc")].iloc[0]
    assert gap["ci_low"] > 0
    same = bootstrap(y, {"a": pd_, "b": pd_}, samples=20, seed=3)
    assert (same.loc[same["model"] == "a minus b", ["ci_low", "ci_high"]] == 0).all(axis=None)


def test_calibration_line_finds_overstated_odds():
    rng = np.random.default_rng(4)
    pd_ = rng.beta(2, 8, 200_000).clip(0.001, 0.999)
    y = (rng.random(len(pd_)) < pd_).astype(int)
    right = calibration_line(y, pd_)
    assert right["slope"] == pytest.approx(1, abs=0.03)
    assert right["intercept"] == pytest.approx(0, abs=0.05)
    odds = 2 * pd_ / (1 - pd_)
    assert calibration_line(y, odds / (1 + odds))["intercept"] == pytest.approx(-0.69, abs=0.05)


def test_psi():
    old, new = np.array([0, 0, 1, 1]), np.array([0, 1, 1, 1])
    expected = (0.25 - 0.5) * np.log(0.5) + (0.75 - 0.5) * np.log(1.5)
    assert psi(old, new, 2) == pytest.approx(expected)
    assert psi(old, old, 5) == 0


def test_groups():
    assert equal_groups([5, 1, 3, 2], 2).tolist() == [2, 1, 2, 1]
    table = by_group(np.array(["a", "a", "b"]), np.array([1, 0, 0]), np.array([0.6, 0.2, 0.1]))
    assert table["default_rate"].tolist() == [0.5, 0]
    assert table["gap"].tolist() == pytest.approx([-0.1, 0.1])
    assert table["auc"].iloc[0] == 1 and np.isnan(table["auc"].iloc[1])
