"""Ranking, calibration and stability measures. Nothing here reads files or fits a PD model."""

import numpy as np
import pandas as pd
from scipy.special import logit
from sklearn.linear_model import LogisticRegression


class _Ranked:
    """Loans sorted by PD once, so each bootstrap sample only needs new weights."""

    def __init__(self, y: np.ndarray, pd_: np.ndarray):
        self.order = np.argsort(pd_, kind="stable")
        self.y = np.asarray(y)[self.order].astype(float)
        ranked = np.asarray(pd_)[self.order]
        self.error = (ranked - self.y) ** 2
        self.starts = np.flatnonzero(np.r_[True, ranked[1:] != ranked[:-1]])  # one per tied PD

    def measure(self, weights: np.ndarray | None = None) -> dict[str, float]:
        w = np.ones(len(self.y)) if weights is None else weights[self.order]
        bad = np.add.reduceat(w * self.y, self.starts)
        good = np.add.reduceat(w * (1 - self.y), self.starts)
        good_below = np.cumsum(good) - good
        # Chance that a random bad loan has a higher PD than a random good one. Ties count half.
        auc = (bad * (good_below + good / 2)).sum() / (bad.sum() * good.sum())
        gap = np.cumsum(good) / good.sum() - np.cumsum(bad) / bad.sum()
        return {
            "auc": auc,
            "gini": 2 * auc - 1,
            "ks": np.abs(gap).max(),
            "brier": (w * self.error).sum() / w.sum(),
        }


def ranking(y: np.ndarray, pd_: np.ndarray) -> dict[str, float]:
    """AUC, Gini, KS and Brier score."""
    return _Ranked(y, pd_).measure()


def bootstrap(y: np.ndarray, pds: dict[str, np.ndarray], samples: int, seed: int) -> pd.DataFrame:
    """Each measure with a 95% interval, for every model and for the first model minus each other.

    All models are measured on the same resampled loans, so a difference has its own interval.
    """
    ranked = {name: _Ranked(y, values) for name, values in pds.items()}
    first, *others = pds
    rng = np.random.default_rng(seed)
    n = len(y)

    def measure(weights=None):
        found = {name: model.measure(weights) for name, model in ranked.items()}
        for other in others:
            found[f"{first} minus {other}"] = {
                key: found[first][key] - found[other][key] for key in found[first]
            }
        return {(model, key): v for model, values in found.items() for key, v in values.items()}

    drawn = pd.DataFrame(
        [measure(np.bincount(rng.integers(0, n, n), minlength=n)) for _ in range(samples)]
    )
    rows = [
        {
            "model": model, "metric": metric, "value": value,
            "ci_low": drawn[model, metric].quantile(0.025),
            "ci_high": drawn[model, metric].quantile(0.975),
        }
        for (model, metric), value in measure().items()
    ]  # fmt: skip
    return pd.DataFrame(rows)


def calibration_line(y: np.ndarray, pd_: np.ndarray) -> dict[str, float]:
    """Slope 1 and intercept 0 mean the PDs are right on average at every level."""
    model = LogisticRegression(alpha=0).fit(logit(np.asarray(pd_)).reshape(-1, 1), y)
    return {"intercept": float(model.intercept_[0]), "slope": float(model.coef_[0, 0])}


def by_group(groups: pd.Series, y: np.ndarray, pd_: np.ndarray) -> pd.DataFrame:
    """Predicted against actual default, with AUC, for each group."""
    frame = pd.DataFrame({"group": np.asarray(groups), "y": np.asarray(y), "pd": np.asarray(pd_)})
    rows = []
    for name, part in frame.groupby("group", sort=True):
        both = part["y"].nunique() == 2
        rows.append(
            {
                "group": name,
                "loans": len(part),
                "defaults": int(part["y"].sum()),
                "default_rate": part["y"].mean(),
                "average_pd": part["pd"].mean(),
                "gap": part["pd"].mean() - part["y"].mean(),
                "auc": ranking(part["y"], part["pd"])["auc"] if both else np.nan,
            }
        )
    return pd.DataFrame(rows)


def equal_groups(values: np.ndarray, count: int) -> np.ndarray:
    """Number loans 1 to `count` in equal-sized groups, lowest value first."""
    order = pd.Series(np.asarray(values)).rank(method="first").to_numpy()
    return np.ceil(order * count / len(order)).astype(int)


def psi(expected: np.ndarray, actual: np.ndarray, groups: int) -> float:
    """Population stability index between two sets of group numbers, 0 to groups - 1."""
    old = np.bincount(expected, minlength=groups) / len(expected)
    new = np.bincount(actual, minlength=groups) / len(actual)
    used = (old > 0) | (new > 0)
    # A group that is empty on one side would give an infinite result, so use a tiny share.
    old, new = np.clip(old[used], 1e-6, None), np.clip(new[used], 1e-6, None)
    return float(((new - old) * np.log(new / old)).sum())
