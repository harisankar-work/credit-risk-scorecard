"""The champion PD model: logistic regression on WoE bins, turned into points."""

import hashlib
import json
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.linear_model import LogisticRegression

from src.binning import Binning
from src.metrics import ranking

BASE_ROW = "(starting points)"


def fit_logistic(woe: pd.DataFrame, y: pd.Series, alpha: float, class_weight=None):
    """L2 logistic regression. The champion never uses class weights."""
    return LogisticRegression(alpha=alpha, class_weight=class_weight, max_iter=1000).fit(woe, y)


@dataclass(frozen=True)
class Scorecard:
    bins: dict[str, Binning]
    coefficients: dict[str, float]
    intercept: float
    scaling: dict  # base_score, base_odds, points_to_double_odds
    shift: float = 0.0  # calibration: calibrated log-odds = shift + slope * raw log-odds
    slope: float = 1.0

    @property
    def features(self) -> list[str]:
        return list(self.coefficients)

    def woe(self, X: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame({name: self.bins[name].transform(X[name]) for name in self.features})

    def raw_log_odds(self, X: pd.DataFrame) -> np.ndarray:
        weights = np.array(list(self.coefficients.values()))
        return self.intercept + self.woe(X).to_numpy() @ weights

    def predict(self, X: pd.DataFrame, calibrated: bool = True) -> np.ndarray:
        """Lifetime PD."""
        raw = self.raw_log_odds(X)
        return expit(self.shift + self.slope * raw if calibrated else raw)

    def calibrate(self, X: pd.DataFrame, y: pd.Series) -> Scorecard:
        """A copy whose PDs match the level of default in these loans. Pass tune."""
        line = LogisticRegression(alpha=0).fit(self.raw_log_odds(X).reshape(-1, 1), y)
        return replace(self, shift=float(line.intercept_[0]), slope=float(line.coef_[0, 0]))

    @property
    def _factor(self) -> float:
        return self.scaling["points_to_double_odds"] / np.log(2)

    def score_from_pd(self, pd_: np.ndarray) -> np.ndarray:
        offset = self.scaling["base_score"] - self._factor * np.log(self.scaling["base_odds"])
        return offset + self._factor * np.log((1 - pd_) / pd_)

    def score(self, X: pd.DataFrame) -> np.ndarray:
        """Higher is safer."""
        return self.score_from_pd(self.predict(X))

    def points(self) -> pd.DataFrame:
        """Points per bin. Starting points plus one row per feature add up to the score."""
        start = self.score_from_pd(expit(self.shift + self.slope * self.intercept))
        rows = [pd.DataFrame({"feature": [BASE_ROW], "bin": [""], "points": [start]})]
        for name, weight in self.coefficients.items():
            table = self.bins[name].table[["bin", "loans", "default_rate", "woe"]].copy()
            table.insert(0, "feature", name)
            table["points"] = -self._factor * self.slope * weight * table["woe"]
            rows.append(table)
        return pd.concat(rows, ignore_index=True)

    def fingerprint(self) -> str:
        """Changes when the model would give a different PD. Used to prove it stayed frozen."""
        parts = {
            "line": [round(v, 6) for v in (self.intercept, self.shift, self.slope)],
            "features": {
                name: {
                    "weight": round(weight, 6),
                    "woe": self.bins[name].table["woe"].round(6).tolist(),
                    "edges": None
                    if self.bins[name].edges is None
                    else [round(float(edge), 6) for edge in self.bins[name].edges],
                    "categories": self.bins[name].categories,
                }
                for name, weight in self.coefficients.items()
            },
        }
        return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def select_features(
    bins: dict[str, Binning],
    woe_train: pd.DataFrame,
    y_train: pd.Series,
    woe_tune: pd.DataFrame,
    y_tune: pd.Series,
    settings: dict,
) -> tuple[list[str], pd.DataFrame, pd.DataFrame]:
    """Apply the selection rules in docs/MODEL_SPEC.md.

    Returns the chosen features, why each other feature was dropped, and the tune AUC of
    every size that was compared.
    """
    dropped = {}
    order = sorted(bins, key=lambda name: -bins[name].iv)
    kept = []
    for name in order:
        if bins[name].iv < settings["min_iv"]:
            dropped[name] = f"IV {bins[name].iv:.4f} is below {settings['min_iv']}"
            continue
        # The stronger feature is already in `kept`, because they arrive in IV order.
        related = woe_train[kept].corrwith(woe_train[name]).abs() if kept else pd.Series()
        if len(related) and related.max() > settings["max_correlation"]:
            dropped[name] = f"Correlation {related.max():.2f} with {related.idxmax()}"
        else:
            kept.append(name)

    def fit(names):
        model = fit_logistic(woe_train[names], y_train, settings["l2_alpha"])
        return pd.Series(model.coef_[0], names), model

    weights, model = fit(kept)
    while (weights >= 0).any():
        worst = weights.idxmax()
        dropped[worst] = f"Wrong sign: coefficient {weights[worst]:+.3f}"
        kept.remove(worst)
        weights, model = fit(kept)

    # Drop the weakest feature one at a time, and compare every size on tune.
    sizes, options = [], {}
    names = kept.copy()
    while True:
        auc = ranking(y_tune, model.predict_proba(woe_tune[names])[:, 1])["auc"]
        valid = bool((weights < 0).all())
        sizes.append({"features": len(names), "tune_auc": auc, "signs_ok": valid,
                      "names": ", ".join(names)})  # fmt: skip
        if valid:
            options[len(names)] = (auc, names.copy())
        if len(names) <= min(settings["min_features"], len(kept)):
            break
        names.remove((weights.abs() * woe_train[names].std()).idxmin())
        weights, model = fit(names)

    allowed = {n: o for n, o in options.items() if n <= settings["max_features"]} or options
    best = max(auc for auc, _ in allowed.values())
    size = min(n for n, (auc, _) in allowed.items() if auc >= best - settings["auc_tolerance"])
    chosen = allowed[size][1]
    for name in kept:
        if name not in chosen:
            dropped[name] = "Adds too little on tune"
    log = [{"feature": n, "iv": bins[n].iv, "decision": dropped.get(n, "Kept")} for n in order]
    return chosen, pd.DataFrame(log), pd.DataFrame(sizes)
