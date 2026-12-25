"""Rival models: the lender's own grade, and XGBoost on the same raw features."""

import itertools
from dataclasses import dataclass

import numpy as np
import pandas as pd
import xgboost as xgb
from scipy.special import expit
from sklearn.linear_model import LogisticRegression

from src.metrics import ranking


@dataclass(frozen=True)
class GradeModel:
    """Every loan gets the train default rate of its grade."""

    rates: dict[str, float]
    overall: float

    def predict(self, grades: pd.Series) -> np.ndarray:
        return grades.map(self.rates).fillna(self.overall).to_numpy(dtype=float)


def fit_grade(grades: pd.Series, y: pd.Series) -> GradeModel:
    return GradeModel(y.groupby(grades).mean().to_dict(), float(y.mean()))


@dataclass(frozen=True)
class BoostedModel:
    booster: xgb.XGBClassifier
    categories: dict[str, list[str]]  # as seen in train
    shift: float
    slope: float

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        raw = self.booster.predict(_prepare(X, self.categories), output_margin=True)
        return expit(self.shift + self.slope * raw.astype(float))


def _prepare(X: pd.DataFrame, categories: dict[str, list[str]]) -> pd.DataFrame:
    """Categories unseen in train become missing."""
    return X.assign(
        **{name: pd.Categorical(X[name], categories=seen) for name, seen in categories.items()}
    )


def fit_boosted(train, tune, categorical: list[str], settings: dict, seed: int):
    """Small search scored on tune, then the same calibration as the champion."""
    categories = {name: sorted(train.X[name].dropna().unique()) for name in categorical}
    X, X_tune = _prepare(train.X, categories), _prepare(tune.X, categories)
    grid = settings["grid"]
    options = [dict(zip(grid, values, strict=True)) for values in itertools.product(*grid.values())]
    if len(options) > settings["max_trials"]:
        raise ValueError(f"{len(options)} XGBoost settings, but at most {settings['max_trials']}")
    rows, best = [], None
    for option in options:
        model = xgb.XGBClassifier(
            **option,
            n_estimators=settings["max_trees"],
            early_stopping_rounds=settings["early_stopping"],
            eval_metric="auc",
            tree_method="hist",
            enable_categorical=True,
            random_state=seed,
        ).fit(X, train.y, eval_set=[(X_tune, tune.y)], verbose=False)
        auc = ranking(tune.y, model.predict(X_tune, output_margin=True))["auc"]
        rows.append({**option, "trees": model.best_iteration + 1, "tune_auc": auc})
        if best is None or auc > best[0]:
            best = (auc, model)
    booster = best[1]
    raw = booster.predict(X_tune, output_margin=True).reshape(-1, 1)
    line = LogisticRegression(alpha=0).fit(raw, tune.y)
    fitted = BoostedModel(booster, categories, float(line.intercept_[0]), float(line.coef_[0, 0]))
    return fitted, pd.DataFrame(rows)
