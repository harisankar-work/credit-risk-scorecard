"""M3: the model table, its splits, and a first look at each feature on train."""

from dataclasses import dataclass

import duckdb
import pandas as pd

from src.binning import Binning, fit_categorical, fit_numeric
from src.config import Config
from src.db import StopRule, connect, run_sql, save_tables

TARGET = "default_flag"
INFO_COLUMNS = ["loan_id", "split", "issue_month", "grade", "sub_grade"]  # never used as features
MODEL_FILE = "champion.joblib"


class OutOfTimeLocked(RuntimeError):
    """Out-of-time loans were requested without permission or before the model was frozen."""


@dataclass(frozen=True)
class Split:
    """One split. The three tables share the same row order."""

    X: pd.DataFrame
    y: pd.Series
    info: pd.DataFrame


def feature_names(cfg: Config) -> list[str]:
    return cfg["features"]["numeric"] + cfg["features"]["categorical"]


def _check_lock(cfg: Config, split: str, allow_oot: bool) -> None:
    if split not in ("train", "tune", "oot"):
        raise ValueError(f"Unknown split: {split}")
    if split != "oot":
        return
    if not allow_oot:
        raise OutOfTimeLocked("Out-of-time loans need allow_oot=True")
    if not (cfg.path("models") / MODEL_FILE).is_file():
        raise OutOfTimeLocked("Freeze a model before opening out-of-time loans")


def load_split(cfg: Config, split: str, allow_oot: bool = False) -> Split:
    """Features, target and identifiers for one split, in loan ID order."""
    _check_lock(cfg, split, allow_oot)
    names = feature_names(cfg)
    columns = ", ".join([*INFO_COLUMNS, *names, TARGET])
    query = f"SELECT {columns} FROM mart_model WHERE split = ? ORDER BY loan_id"
    with connect(cfg) as con:
        rows = con.execute(query, [split]).df()
    return Split(rows[names], rows[TARGET], rows[INFO_COLUMNS])


def load_outcomes(cfg: Config, split: str, allow_oot: bool = False) -> pd.DataFrame:
    """Payments and recoveries for one split, in the same row order as load_split."""
    _check_lock(cfg, split, allow_oot)
    query = """SELECT mart_outcomes.* FROM mart_outcomes
        JOIN mart_model USING (loan_id) WHERE split = ? ORDER BY loan_id"""
    with connect(cfg) as con:
        return con.execute(query, [split]).df()


def to_bands(values: pd.Series, edges: list) -> pd.Series:
    """Put amounts into named bands. Each band includes its upper limit."""
    middle = [f"{low + 1:,} to {high:,}" for low, high in zip(edges, edges[1:], strict=False)]
    labels = [f"{edges[0]:,} or less", *middle, f"Over {edges[-1]:,}"]
    return pd.cut(values, [-float("inf"), *edges, float("inf")], labels=labels).astype(object)


def fit_bins(
    cfg: Config, X: pd.DataFrame, y: pd.Series, names: list[str] | None = None
) -> dict[str, Binning]:
    """Learn bins for the named features, or for all of them. Pass train only."""
    settings, categorical = cfg["scorecard"], cfg["features"]["categorical"]
    return {
        name: (fit_categorical if name in categorical else fit_numeric)(X[name], y, settings)
        for name in names or feature_names(cfg)
    }


def _check_leakage(con: duckdb.DuckDBPyConnection, cfg: Config) -> dict[str, int]:
    """Stop if the model table breaks a leakage rule. Return loans per split."""
    found = {row[0] for row in con.execute("DESCRIBE mart_model").fetchall()}
    expected = {*INFO_COLUMNS, *feature_names(cfg), TARGET}
    if found != expected:
        raise StopRule(f"mart_model has unexpected columns: {sorted(found ^ expected)}")
    rows, ids = con.execute("SELECT count(*), count(DISTINCT loan_id) FROM mart_model").fetchone()
    if rows != ids:
        raise StopRule(f"{rows - ids} loans appear more than once in mart_model")
    periods = con.execute("""
        SELECT split, count(*), min(issue_month), max(issue_month) FROM mart_model
        GROUP BY split ORDER BY min(issue_month)""").fetchall()
    in_order = all(a[3] < b[2] for a, b in zip(periods, periods[1:], strict=False))
    if [row[0] for row in periods] != ["train", "tune", "oot"] or not in_order:
        raise StopRule(f"Splits are missing, overlap or are out of order: {periods}")
    return {split: count for split, count, _, _ in periods}


def features(cfg: Config) -> dict:
    """Build the model tables and the train-only feature reports."""
    dates = {
        f"{split}_{end}": cfg["splits"][split][i]
        for split in ("train", "tune", "oot")
        for i, end in enumerate(("from", "to"))
    }
    delay = cfg["loss"]["months_from_last_payment_to_default"]
    with connect(cfg) as con:
        run_sql(con, "03_marts.sql", {**dates, "months_from_last_payment_to_default": delay})
        counts = _check_leakage(con, cfg)

    train = load_split(cfg, "train")
    bins = fit_bins(cfg, train.X, train.y)
    summary = pd.DataFrame(
        {
            "feature": name,
            "type": "numeric" if fitted.edges is not None else "categorical",
            "missing_share": fitted.table["share"].iloc[-1],
            "bins": len(fitted.table) - 1,
            "iv": fitted.iv,
            "one_sided": fitted.one_sided,
            "investigate": fitted.one_sided or fitted.iv > cfg["scorecard"]["investigate_iv"],
        }
        for name, fitted in bins.items()
    ).sort_values("iv", ascending=False)
    detail = pd.concat([b.table.assign(feature=name) for name, b in bins.items()])
    detail = detail[["feature", *detail.columns.drop("feature")]]

    save_tables(cfg, {"univariate.csv": summary, "feature_bins.csv": detail})
    return {**counts, "features_to_investigate": int(summary["investigate"].sum())}
