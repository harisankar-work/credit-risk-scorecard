"""M6: loss given default, exposure, and an ECL-style expected loss.

Not RBI or IFRS 9 compliant. The stress settings are illustrative assumptions.
"""

from dataclasses import dataclass

import joblib
import numpy as np
import pandas as pd

from src.config import Config
from src.db import StopRule, connect, save_tables
from src.features import load_outcomes, load_split, to_bands
from src.validate import load_models

LGD_FILE = "lgd.joblib"


def scheduled_balance(amount, annual_rate_pct, term: int, paid: int):
    """What is still owed after `paid` payments, if every payment was on time."""
    i = np.asarray(annual_rate_pct) / 1200
    whole = (1 + i) ** term
    return amount * (whole - (1 + i) ** paid) / (whole - 1)


def fold_timing(timing: pd.DataFrame, term: int) -> np.ndarray:
    """Share of defaults in months 1 to `term`. Later defaults count in the last month."""
    month = timing["months_on_book"].clip(1, term)
    return (
        timing["share_of_defaults"]
        .groupby(month)
        .sum()
        .reindex(range(1, term + 1), fill_value=0)
        .to_numpy()
    )


def exposure(amount, annual_rate_pct, timing: np.ndarray, delay: int) -> dict[str, np.ndarray]:
    """Expected balance at default if the loan defaults: sum of f(t) x EAD(t), with DF(t).

    ECL is this multiplied by PD and LGD, so scenarios don't need the monthly loop again.
    """
    term = len(timing)
    rate = np.asarray(annual_rate_pct, dtype=float)
    if (rate <= 0).any():
        raise ValueError("Interest rates must be above zero")
    total = {name: np.zeros(len(rate)) for name in ("first_year", "lifetime", "undiscounted")}
    for t, share in enumerate(timing, start=1):
        ead = share * scheduled_balance(amount, rate, term, max(t - delay, 0))
        discounted = ead / (1 + rate / 1200) ** t
        total["undiscounted"] += ead
        total["lifetime"] += discounted
        if t <= 12:
            total["first_year"] += discounted
    return total


def stress_pd(pd_: np.ndarray, multiplier: float) -> np.ndarray:
    """Multiply the odds, not the PD, so the result stays below 1."""
    odds = multiplier * pd_ / (1 - pd_)
    return odds / (1 + odds)


def realised_lgd(outcomes: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """EAD and LGD for defaulted loans, plus counts of what was excluded or limited."""
    defaulted = outcomes[outcomes["realised_ead"].notna()]
    used = defaulted[defaulted["realised_ead"] > 0]
    ead = used["realised_ead"]
    raw = 1 - (used["recoveries"] - used["collection_recovery_fee"]) / ead
    counts = {
        "defaults": len(defaulted),
        "excluded_no_exposure": len(defaulted) - len(used),
        "limited_to_0_or_1": int(((raw < 0) | (raw > 1)).sum()),
    }
    return pd.DataFrame({"ead": ead, "lgd": raw.clip(0, 1)}), counts


@dataclass(frozen=True)
class LgdModel:
    overall: float
    segments: dict[tuple[str, str], float]  # empty when one average is used for every loan

    def predict(self, X: pd.DataFrame, size_edges: list) -> np.ndarray:
        keys = zip(to_bands(X["loan_amnt"], size_edges), X["purpose"], strict=True)
        return np.array([self.segments.get(key, self.overall) for key in keys])


def _segment_table(X: pd.DataFrame, losses: pd.DataFrame, size_edges: list) -> pd.DataFrame:
    frame = losses.assign(
        size=to_bands(X["loan_amnt"], size_edges).loc[losses.index],
        purpose=X["purpose"].loc[losses.index],
        loss=losses["ead"] * losses["lgd"],
    )
    table = frame.groupby(["size", "purpose"], as_index=False).agg(
        defaults=("ead", "size"), ead=("ead", "sum"), loss=("loss", "sum")
    )
    return table.assign(lgd=table["loss"] / table["ead"])


def fit_lgd(cfg: Config, train, train_losses, tune, tune_losses):
    """Compare one average with segment averages on tune, and keep the simpler unless beaten."""
    settings = cfg["loss"]
    edges = settings["size_bands"]
    overall = float(np.average(train_losses["lgd"], weights=train_losses["ead"]))
    table = _segment_table(train.X, train_losses, edges)
    table["used"] = table["defaults"] >= settings["min_defaults_per_lgd_segment"]
    big = table[table["used"]]
    keys = zip(big["size"], big["purpose"], strict=True)
    segments = dict(zip(keys, big["lgd"], strict=True))

    rows = []
    options = {"One average": LgdModel(overall, {}), "Segments": LgdModel(overall, segments)}
    for name, model in options.items():
        guess = model.predict(tune.X.loc[tune_losses.index], edges)
        weights = tune_losses["ead"]
        rows.append(
            {
                "model": name,
                "tune_error": np.sqrt(
                    np.average((tune_losses["lgd"] - guess) ** 2, weights=weights)
                ),
                "predicted_lgd": np.average(guess, weights=weights),
                "actual_lgd": np.average(tune_losses["lgd"], weights=weights),
            }
        )
    compared = pd.DataFrame(rows)
    simple, segmented = compared["tune_error"]
    better = segmented <= simple * (1 - settings["min_lgd_gain"])
    compared["chosen"] = [not better, better]
    return options["Segments" if better else "One average"], table, compared


def portfolio(cfg: Config, split: str) -> pd.DataFrame:
    """One row per loan: PD, score band, ECL under each scenario, and what really happened.

    Loan-level, so it stays in memory and is never written to reports.
    """
    champion, _ = load_models(cfg)
    lgd_model = joblib.load(cfg.path("models") / LGD_FILE)
    data = load_split(cfg, split, allow_oot=True)
    outcomes = load_outcomes(cfg, split, allow_oot=True)
    settings, term = cfg["loss"], cfg["population"]["term_months"]
    with connect(cfg) as con:
        timing = fold_timing(con.execute("SELECT * FROM rpt_default_timing").df(), term)

    # Bands have equal numbers of train loans. Band 1 is the riskiest.
    train_scores = champion.score(load_split(cfg, "train").X)
    count = cfg["validation"]["score_bands"]
    edges = np.quantile(train_scores, np.arange(1, count) / count)
    score = champion.score(data.X)

    pd_ = champion.predict(data.X)
    lgd = lgd_model.predict(data.X, settings["size_bands"])
    amount = outcomes["funded_amnt"].to_numpy()
    held = exposure(
        amount, outcomes["int_rate_pct"], timing, settings["months_from_last_payment_to_default"]
    )
    rows = pd.DataFrame(
        {
            "quarter": data.info["issue_month"].dt.to_period("Q").astype(str),
            "band": np.searchsorted(edges, score, side="right") + 1,
            "purpose": data.X["purpose"],
            "grade": data.info["grade"],
            "sub_grade": data.info["sub_grade"],
            "annual_inc": data.X["annual_inc"],
            "home_ownership": data.X["home_ownership"],
            "default_flag": data.y,
            "score": score,
            "pd": pd_,
            "lgd": lgd,
            "funded_amnt": amount,
            "expected_ead": held["undiscounted"],
            "predicted_loss": pd_ * lgd * held["undiscounted"],
        }
    )
    rows["ecl_life_weighted"] = 0.0
    for name, scenario in settings["scenarios"].items():
        factor = stress_pd(pd_, scenario["odds_multiplier"]) * np.minimum(
            lgd + scenario["lgd_add"], 1
        )
        rows[f"ecl_12m_{name}"] = factor * held["first_year"]
        rows[f"ecl_life_{name}"] = factor * held["lifetime"]
        rows["ecl_life_weighted"] += scenario["weight"] * rows[f"ecl_life_{name}"]

    losses, _ = realised_lgd(outcomes)
    rows["realised_ead"] = losses["ead"].reindex(rows.index, fill_value=0)
    rows["realised_loss"] = (losses["ead"] * losses["lgd"]).reindex(rows.index, fill_value=0)
    # Recoveries are already inside total_pymnt.
    rows["net_return"] = (
        outcomes["total_pymnt"] - outcomes["collection_recovery_fee"] - outcomes["funded_amnt"]
    )
    rows.attrs["band_edges"] = edges.tolist()
    return rows


def _ecl_columns(cfg: Config) -> list[str]:
    names = cfg["loss"]["scenarios"]
    return [f"ecl_{h}_{n}" for h in ("12m", "life") for n in names] + ["ecl_life_weighted"]


def _by(rows: pd.DataFrame, key: str, columns: list[str]) -> pd.DataFrame:
    table = rows.groupby(key).agg(
        loans=("pd", "size"), defaults=("default_flag", "sum"), average_pd=("pd", "mean"),
        funded_amount=("funded_amnt", "sum"), **{c: (c, "sum") for c in columns},
    )  # fmt: skip
    return table.reset_index()


def _backtest(rows: pd.DataFrame) -> pd.DataFrame:
    parts = [("Overall", pd.Series("All", index=rows.index))]
    parts += [("Score band", rows["band"]), ("Issue quarter", rows["quarter"])]
    tables = []
    for name, group in parts:
        table = rows.groupby(group.rename("group"))[["predicted_loss", "realised_loss"]].sum()
        tables.append(table.reset_index().assign(dimension=name))
    table = pd.concat(tables)
    table["ratio"] = table["predicted_loss"] / table["realised_loss"]
    return table[["dimension", "group", "predicted_loss", "realised_loss", "ratio"]]


def loss_gap(rows: pd.DataFrame) -> pd.DataFrame:
    """Swap one prediction at a time for what happened. The three effects add up to the gap."""
    actual = rows["default_flag"]
    steps = [
        rows["predicted_loss"].sum(),
        (actual * rows["expected_ead"] * rows["lgd"]).sum(),
        (actual * rows["realised_ead"] * rows["lgd"]).sum(),
        rows["realised_loss"].sum(),
    ]
    names = ["PD: more or fewer defaults than predicted",
             "EAD: balance at default differs from the schedule",
             "LGD: recoveries differ from train"]  # fmt: skip
    table = pd.DataFrame({"effect": names, "amount": -np.diff(steps)})
    total = {"effect": "Total gap, predicted minus realised", "amount": steps[0] - steps[-1]}
    table = pd.concat([table, pd.DataFrame([total])], ignore_index=True)
    return table.assign(share_of_realised=table["amount"] / steps[-1])


def ecl(cfg: Config) -> dict:
    """Fit LGD on train, then report expected and realised loss on later loans."""
    load_models(cfg)
    train, tune = load_split(cfg, "train"), load_split(cfg, "tune")
    found = {s: realised_lgd(load_outcomes(cfg, s)) for s in ("train", "tune")}
    model, segments, compared = fit_lgd(cfg, train, found["train"][0], tune, found["tune"][0])
    joblib.dump(model, cfg.path("models") / LGD_FILE)

    rows = portfolio(cfg, "oot")
    found["oot"] = realised_lgd(load_outcomes(cfg, "oot", allow_oot=True))
    columns = _ecl_columns(cfg)
    by_band, by_purpose = _by(rows, "band", columns), _by(rows, "purpose", columns)
    for table in (by_band, by_purpose):
        if not np.allclose(table[columns].sum(), rows[columns].sum()):
            raise StopRule("Segment ECL doesn't add up to the total")

    funded = rows["funded_amnt"].sum()
    totals = pd.DataFrame({"measure": columns, "amount": rows[columns].sum().to_numpy()})
    save_tables(
        cfg,
        {
            "lgd_summary.csv": pd.DataFrame(
                {
                    "split": split,
                    **counts,
                    "ead": losses["ead"].sum(),
                    "loss": (losses["ead"] * losses["lgd"]).sum(),
                    "lgd": np.average(losses["lgd"], weights=losses["ead"]),
                }
                for split, (losses, counts) in found.items()
            ),
            "lgd_segments.csv": segments,
            "lgd_comparison.csv": compared,
            "ecl_summary.csv": totals.assign(share_of_funded=totals["amount"] / funded),
            "ecl_by_band.csv": by_band,
            "ecl_by_purpose.csv": by_purpose,
            "loss_backtest.csv": _backtest(rows),
            "loss_gap.csv": loss_gap(rows),
        },
    )
    return {"oot": len(rows), "train_defaults_for_lgd": len(found["train"][0])}
