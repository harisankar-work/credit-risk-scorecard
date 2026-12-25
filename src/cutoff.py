"""M7: what each PD cut-off would do to approvals, losses and return."""

import numpy as np
import pandas as pd

from src.benchmarks import fit_grade
from src.charts import COLOURS, INK, SOFT_INK, new_chart, save_charts
from src.config import Config
from src.db import StopRule, save_tables
from src.features import load_split, to_bands
from src.loss import portfolio
from src.metrics import by_group, equal_groups


def tradeoff(rows: pd.DataFrame, cutoffs: list[float], draws: int, seed: int) -> pd.DataFrame:
    """Results of approving loans with PD at or below each cut-off, lowest first.

    `random_*` columns decline the same number of loans at random, averaged over the draws.
    The gap between the two is what the model adds beyond lending less.
    """
    loss, value = rows["realised_loss"].to_numpy(), rows["net_return"].to_numpy()
    n, approved = len(rows), [rows["pd"].to_numpy() <= cut for cut in cutoffs]
    counts = np.array([mask.sum() for mask in approved])
    rng = np.random.default_rng(seed)
    random_loss, random_return = np.zeros(len(cutoffs)), np.zeros(len(cutoffs))
    for _ in range(draws):
        order = rng.permutation(n)
        # The first k loans of a random order are a random approval of k loans.
        random_loss += np.r_[0, np.cumsum(loss[order])][counts] / draws
        random_return += np.r_[0, np.cumsum(value[order])][counts] / draws

    table = pd.DataFrame(
        {
            "cutoff_pd": cut,
            "approved": int(mask.sum()),
            "approval_rate": mask.mean(),
            "approved_amount": rows["funded_amnt"][mask].sum(),
            "approval_rate_amount": rows["funded_amnt"][mask].sum() / rows["funded_amnt"].sum(),
            "default_rate": rows["default_flag"][mask].mean(),
            "realised_loss": loss[mask].sum(),
            "net_return": value[mask].sum(),
        }
        for cut, mask in zip(cutoffs, approved, strict=True)
    )
    # Return on the loans this cut-off adds to the one before it, per dollar lent.
    added = table[["net_return", "approved_amount"]].diff().fillna(table)
    table["band_return"] = added["net_return"] / added["approved_amount"]
    # What the declined loans earned per dollar lent. Declining pays only if funding and
    # running costs are higher than this.
    declined = rows["funded_amnt"].sum() - table["approved_amount"]
    table["declined_return"] = (value.sum() - table["net_return"]) / declined.where(declined > 0)
    table["random_loss"], table["random_net_return"] = random_loss, random_return
    table["loss_reduction"] = 1 - table["realised_loss"] / loss.sum()
    table["random_loss_reduction"] = 1 - table["random_loss"] / loss.sum()
    table["beyond_volume"] = table["loss_reduction"] - table["random_loss_reduction"]
    table["return_change"] = table["net_return"] / value.sum() - 1
    return table


def _grid(cfg: Config) -> list[float]:
    settings = cfg["cutoff"]
    steps = np.arange(settings["lowest_pd"], settings["highest_pd"] + 1e-9, settings["step"])
    return sorted({round(float(step), 4) for step in steps})


def _alternatives(cfg: Config) -> list[float]:
    chosen, gap = cfg["cutoff"]["chosen_pd"], cfg["cutoff"]["alternative_gap"]
    return [round(chosen + change, 4) for change in (-gap, 0, gap)]


def _groups(cfg: Config, rows: pd.DataFrame) -> pd.DataFrame:
    """Who the cut-off declines. Not a full fairness test: there are no protected fields."""
    approved = rows["pd"] <= cfg["cutoff"]["chosen_pd"]
    parts = {
        "Income band": to_bands(rows["annual_inc"], cfg["validation"]["income_bands"]),
        "Home ownership": rows["home_ownership"],
    }
    tables = []
    for name, group in parts.items():
        frame = pd.DataFrame({"group": group, "ok": approved, "bad": rows["default_flag"]})
        table = frame.groupby("group").agg(
            loans=("ok", "size"), approval_rate=("ok", "mean"), default_rate=("bad", "mean")
        )
        tables.append(table.reset_index().assign(dimension=name))
    table = pd.concat(tables)
    return table[["dimension", "group", "loans", "approval_rate", "default_rate"]]


def against_lender(rows: pd.DataFrame, ratings: dict, approved: int, seed: int) -> pd.DataFrame:
    """Approve the same number of loans by each rating, safest first. Ties break at random."""
    ties = np.random.default_rng(seed).random(len(rows))
    loss, value = rows["realised_loss"].to_numpy(), rows["net_return"].to_numpy()
    table = []
    for name, risk in ratings.items():
        kept = np.lexsort((ties, np.asarray(risk)))[:approved]
        table.append(
            {
                "declined_by": name,
                "approved": approved,
                "loss_reduction": 1 - loss[kept].sum() / loss.sum(),
                "return_change": value[kept].sum() / value.sum() - 1,
            }
        )
    return pd.DataFrame(table)


def _risk_groups(rows: pd.DataFrame) -> pd.DataFrame:
    """Return per dollar lent in ten equal groups, safest first."""
    group = pd.Series(equal_groups(rows["pd"], 10), index=rows.index, name="risk_group")
    table = by_group(group, rows["default_flag"], rows["pd"]).rename(columns={"group": group.name})
    sums = rows.groupby(group)[["net_return", "funded_amnt"]].sum()
    table["return_per_dollar"] = (sums["net_return"] / sums["funded_amnt"]).to_numpy()
    return table[["risk_group", "loans", "average_pd", "default_rate", "return_per_dollar"]]


def tradeoff_chart(cfg: Config, table: pd.DataFrame):
    fig, ax = new_chart(
        cfg,
        "Loss avoided by declining the riskiest loans",
        "Tune loans. The gap between the lines is what the model adds beyond lending less.",
        "Share of loans approved",
        "Realised loss avoided",
    )
    lines = (("loss_reduction", "Scorecard", COLOURS[0], 2),
             ("random_loss_reduction", "Random declines", SOFT_INK, 1.5))  # fmt: skip
    for column, label, colour, width in lines:
        ax.plot(table["approval_rate"], table[column], color=colour, linewidth=width, label=label)
    chosen = table[table["cutoff_pd"] == cfg["cutoff"]["chosen_pd"]].iloc[0]
    ax.plot(chosen["approval_rate"], chosen["loss_reduction"], "o", color=COLOURS[0], markersize=10,
            markeredgecolor="white", markeredgewidth=2)  # fmt: skip
    ax.annotate(
        f"{chosen['cutoff_pd']:.0%} PD cut-off\n{chosen['approval_rate']:.0%} approved\n"
        f"{chosen['loss_reduction']:.0%} less loss",
        (chosen["approval_rate"], chosen["loss_reduction"]), xytext=(10, 6),
        textcoords="offset points", fontsize=9, color=INK,
    )  # fmt: skip
    ax.xaxis.set_major_formatter("{x:.0%}")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.legend(frameon=False, loc="lower left", labelcolor=INK)
    return fig


def cutoff(cfg: Config) -> dict:
    settings, seed = cfg["cutoff"], cfg["seed"]
    tune = portfolio(cfg, "tune")
    chosen = settings["chosen_pd"]
    grid = _grid(cfg) if chosen is None else sorted({*_grid(cfg), *_alternatives(cfg)})
    table = tradeoff(tune, grid, settings["random_draws"], seed)
    save_tables(cfg, {"cutoff_tune.csv": table})
    if chosen is None:
        raise StopRule("Choose cutoff.chosen_pd in the config, using cutoff_tune.csv only")

    # Later loans see the chosen cut-off and its two neighbours, not the whole grid.
    oot = portfolio(cfg, "oot")
    result = tradeoff(oot, _alternatives(cfg), settings["random_draws"], seed)
    # Reporting only: the lender's own ratings, as train default rates. They choose nothing.
    train = load_split(cfg, "train")
    ratings = {"Scorecard": oot["pd"]}
    for name, column in (("Grade", "grade"), ("Sub-grade", "sub_grade")):
        ratings[name] = fit_grade(train.info[column], train.y).predict(oot[column])
    approved = int((oot["pd"] <= chosen).sum())
    save_tables(
        cfg,
        {
            "cutoff_oot.csv": result,
            "cutoff_groups.csv": _groups(cfg, oot),
            "cutoff_lender.csv": against_lender(oot, ratings, approved, seed),
            "risk_group_returns.csv": _risk_groups(oot),
        },
    )
    save_charts(cfg, {"cutoff.png": tradeoff_chart(cfg, table)})
    return {"tune": len(tune), "oot": len(oot)}
