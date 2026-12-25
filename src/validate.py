"""M5: test the frozen models on later loans. This is the first stage to read them."""

import datetime as dt
import json

import joblib
import numpy as np
import pandas as pd

from src.benchmarks import fit_grade
from src.charts import COLOURS, INK, SOFT_INK, new_chart, save_charts
from src.config import Config
from src.db import StopRule, save_tables
from src.features import MODEL_FILE, Split, fit_bins, load_split, to_bands
from src.metrics import bootstrap, by_group, calibration_line, equal_groups, psi, ranking
from src.scorecard import Scorecard, fit_logistic
from src.train import CARD_FILE, OPENED_FILE, RIVALS_FILE

CHAMPION, GRADE, BOOSTED = "Scorecard", "Grade only", "XGBoost"
SUB_GRADE = "Sub-grade only"  # added after the later loans were opened, for reporting only


def load_models(cfg: Config) -> tuple[Scorecard, dict]:
    """The frozen champion and its rivals. Stops if the files don't match the model card."""
    champion = joblib.load(cfg.path("models") / MODEL_FILE)
    card = json.loads((cfg.path("reports") / CARD_FILE).read_text(encoding="utf-8"))
    if card["model_fingerprint"] != champion.fingerprint():
        raise StopRule("The saved model doesn't match its model card. Run the train stage again")
    return champion, joblib.load(cfg.path("models") / RIVALS_FILE)


def predict_all(champion: Scorecard, rivals: dict, data: Split) -> dict[str, np.ndarray]:
    return {
        CHAMPION: champion.predict(data.X),
        GRADE: rivals["grade"].predict(data.info["grade"]),
        BOOSTED: rivals["boosted"].predict(data.X),
    }


def _record_opening(cfg: Config, champion: Scorecard) -> None:
    """Note the model that was tested. The first record is never replaced."""
    file = cfg.path("reports") / OPENED_FILE
    if not cfg.sample and file.is_file():
        first = json.loads(file.read_text(encoding="utf-8"))
        if first["model_fingerprint"] != champion.fingerprint():
            raise StopRule(f"A different model was already tested on these loans. See {file}")
        return
    record = {
        "first_opened": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "model_fingerprint": champion.fingerprint(),
    }
    file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def _calibration(champion: Scorecard, pds: dict, oot: Split) -> tuple[pd.DataFrame, pd.DataFrame]:
    versions = {f"{CHAMPION}, before calibration": champion.predict(oot.X, False), **pds}
    summary = pd.DataFrame(
        {
            "model": name,
            "average_pd": pd_.mean(),
            "default_rate": oot.y.mean(),
            "gap": pd_.mean() - oot.y.mean(),
            "brier": ranking(oot.y, pd_)["brier"],
            **calibration_line(oot.y, pd_),
        }
        for name, pd_ in versions.items()
    )
    deciles = pd.concat(
        by_group(equal_groups(pds[name], 10), oot.y, pds[name]).assign(model=name)
        for name in (CHAMPION, BOOSTED)  # grade has too few distinct values for ten groups
    ).rename(columns={"group": "decile"})
    return summary, deciles.drop(columns="auc")


def _stability(cfg: Config, champion: Scorecard, train: Split, oot: Split) -> pd.DataFrame:
    limits = cfg["validation"]
    scores = champion.score(train.X)
    edges = np.quantile(scores, np.arange(0.1, 1, 0.1))
    old, new = np.searchsorted(edges, scores), np.searchsorted(edges, champion.score(oot.X))
    rows = [("Score", psi(old, new, 10))]
    for name in champion.features:
        bins = champion.bins[name]
        count = len(bins.table)
        rows.append((name, psi(bins.assign(train.X[name]), bins.assign(oot.X[name]), count)))
    table = pd.DataFrame(rows, columns=["item", "psi"])
    names = ["stable", "watch", "investigate"]
    levels = np.searchsorted([limits["psi_watch"], limits["psi_investigate"]], table["psi"])
    table["reading"] = [names[level] for level in levels]
    return table


def _segments(cfg: Config, pd_: np.ndarray, oot: Split) -> pd.DataFrame:
    groups = {
        "Issue quarter": oot.info["issue_month"].dt.to_period("Q").astype(str),
        "Income band": to_bands(oot.X["annual_inc"], cfg["validation"]["income_bands"]),
        "Loan size": to_bands(oot.X["loan_amnt"], cfg["loss"]["size_bands"]),
        "Purpose": oot.X["purpose"],
    }
    parts = [by_group(g, oot.y, pd_).assign(dimension=name) for name, g in groups.items()]
    table = pd.concat(parts)
    return table[["dimension", *table.columns.drop("dimension")]]


def _refit(cfg: Config, names: list[str], data: Split, y: pd.Series | None = None):
    """New bins and coefficients for a sensitivity test. Never saved as a model."""
    y = data.y if y is None else y
    bins = fit_bins(cfg, data.X, y, names)
    woe = pd.DataFrame({name: b.transform(data.X[name]) for name, b in bins.items()})
    line = fit_logistic(woe, y, cfg["scorecard"]["l2_alpha"])
    weights = dict(zip(names, map(float, line.coef_[0]), strict=True))
    return Scorecard(bins, weights, float(line.intercept_[0]), {})


def _sensitivity(cfg: Config, champion: Scorecard, train: Split, oot: Split) -> pd.DataFrame:
    base = ranking(oot.y, champion.predict(oot.X))["auc"]
    spread = champion.woe(train.X).std() * pd.Series(champion.coefficients).abs()
    strongest = spread.idxmax()

    def auc(model):
        return ranking(oot.y, model.predict(oot.X, calibrated=False))["auc"]

    without = _refit(cfg, [n for n in champion.features if n != strongest], train)

    late = train.info["issue_month"] >= f"{cfg['splits']['train'][1].year}-01-01"
    last_year = Split(
        *(part[late].reset_index(drop=True) for part in (train.X, train.y, train.info))
    )
    recent = _refit(cfg, champion.features, last_year)

    share = cfg["validation"]["income_shock"]
    lower = oot.X.assign(
        annual_inc=oot.X["annual_inc"] * share,
        loan_to_income=oot.X["loan_to_income"] / share,
        dti=oot.X["dti"] / share,  # the same debt payments over a smaller income
    )
    before, after = champion.predict(oot.X), champion.predict(lower)

    rng = np.random.default_rng(cfg["seed"])
    # One shuffle proves little: its random direction can resemble real risk by luck, because
    # the features are related. This checks the fitting and scoring code, such as rows matched to
    # the wrong loan. It can't find a leaking feature, whose link to the target it also breaks.
    shuffled = []
    for _ in range(cfg["validation"]["target_shuffles"]):
        target = pd.Series(rng.permutation(train.y.to_numpy()))
        shuffled.append(auc(_refit(cfg, champion.features, train, target)))
    rows = [
        ("Champion", "OOT AUC", base),
        (f"Without {strongest}", "OOT AUC", auc(without)),
        ("Refit on the last train year", "OOT AUC", auc(recent)),
        ("Refit on the last train year", "Coefficients with the wrong sign",
         sum(weight >= 0 for weight in recent.coefficients.values())),
        ("Income lower by 10%", "Average PD before", before.mean()),
        ("Income lower by 10%", "Average PD after", after.mean()),
        ("Income lower by 10%", "Share of loans whose PD rises", (after > before).mean()),
        ("Shuffled train target", "Average OOT AUC", np.mean(shuffled)),
        ("Shuffled train target", "Lowest OOT AUC", np.min(shuffled)),
        ("Shuffled train target", "Highest OOT AUC", np.max(shuffled)),
    ]  # fmt: skip
    return pd.DataFrame(rows, columns=["test", "measure", "value"])


def check_alarm(results: pd.DataFrame, limit: float) -> None:
    """Stop if any model ranks better than this data should allow."""
    highest = results.loc[results["metric"] == "auc", "value"].max()
    if highest > limit:
        raise StopRule(f"AUC of {highest:.3f} is a leakage alarm. Investigate before going on")


def calibration_chart(cfg: Config, deciles: pd.DataFrame):
    rows = deciles[deciles["model"] == CHAMPION]
    fig, ax = new_chart(
        cfg,
        "Predicted and actual default on later loans",
        "Out-of-time loans in ten equal groups, safest to riskiest by scorecard PD.",
        "Risk group (1 = safest)",
        "Default rate",
    )
    ax.plot(rows["decile"], rows["average_pd"], color=SOFT_INK, linewidth=1.8, label="Predicted")
    ax.plot(
        rows["decile"], rows["default_rate"], "o", color=COLOURS[0], markersize=9, label="Actual",
        markeredgecolor="white", markeredgewidth=1.5,
    )  # fmt: skip
    ax.set_xticks(range(1, 11))
    ax.set_ylim(bottom=0)
    ax.legend(frameon=False, loc="upper left", labelcolor=INK)
    return fig


def validate(cfg: Config) -> dict:
    champion, rivals = load_models(cfg)
    train, tune = load_split(cfg, "train"), load_split(cfg, "tune")
    _record_opening(cfg, champion)
    oot = load_split(cfg, "oot", allow_oot=True)

    samples, seed = cfg["validation"]["bootstrap_samples"], cfg["seed"]
    # The lender's finer rating, turned into PDs with train default rates, as for grade.
    sub_grade = fit_grade(train.info["sub_grade"], train.y)
    pds, tune_pds = (
        {**predict_all(champion, rivals, d), SUB_GRADE: sub_grade.predict(d.info["sub_grade"])}
        for d in (oot, tune)
    )
    found = {"tune": (tune.y, tune_pds), "oot": (oot.y, pds)}
    results = pd.concat(
        bootstrap(y.to_numpy(), values, samples, seed).assign(split=split)
        for split, (y, values) in found.items()
    )
    # Sub-grade is a ranking benchmark only. Its rarest levels have train default rates of 0% or
    # 100%, which have no log odds.
    summary, deciles = _calibration(
        champion, {name: pd_ for name, pd_ in pds.items() if name != SUB_GRADE}, oot
    )
    save_tables(
        cfg,
        {
            "model_metrics.csv": results[["split", *results.columns.drop("split")]],
            "calibration_summary.csv": summary,
            "calibration_deciles.csv": deciles[["model", *deciles.columns.drop("model")]],
            "stability.csv": _stability(cfg, champion, train, oot),
            "segments.csv": _segments(cfg, pds[CHAMPION], oot),
            "purpose_development.csv": pd.concat(
                by_group(d.X["purpose"], d.y, champion.predict(d.X)).assign(split=name)
                for name, d in (("train", train), ("tune", tune))
            ),
            "sensitivity.csv": _sensitivity(cfg, champion, train, oot),
            "split_summary.csv": pd.DataFrame(
                {
                    "split": name,
                    "from": data.info["issue_month"].min().date(),
                    "to": data.info["issue_month"].max().date(),
                    "loans": len(data.y),
                    "defaults": int(data.y.sum()),
                    "default_rate": data.y.mean(),
                }
                for name, data in (("train", train), ("tune", tune), ("oot", oot))
            ),
        },
    )
    save_charts(cfg, {"calibration.png": calibration_chart(cfg, deciles)})

    check_alarm(results, cfg["validation"]["leakage_alarm_auc"])
    return {"oot": len(oot.y)}
