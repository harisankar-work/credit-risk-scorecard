"""M2: how defaults build up over a loan's life, by issue quarter."""

import datetime as dt

import pandas as pd
from matplotlib.figure import Figure
from matplotlib.ticker import MultipleLocator

from src.charts import COLOURS, INK, SOFT_INK, new_chart, save_charts
from src.config import Config
from src.db import StopRule, connect, run_sql, write_reports

# Table in the database: file in reports/tables/
REPORTS = {
    "rpt_vintage": "vintage_curves.csv",
    "rpt_default_timing": "default_timing.csv",
    "rpt_grade_quarter": "grade_quarter.csv",
    "rpt_vintage_check": "vintage_check.csv",
}


X_LABEL = "Months since issue"


def _mark_term(ax, term: int, offset: float = 0) -> None:
    ax.axvline(term + offset, color=SOFT_INK, linewidth=1.2, dashes=(6, 4), zorder=1)
    ax.annotate(
        f"Term ends: {term}", (term + offset, 1), xycoords=("data", "axes fraction"),
        xytext=(-5, -4), textcoords="offset points", ha="right", va="top",
        fontsize=8.5, color=SOFT_INK,
    )  # fmt: skip


def vintage_chart(cfg: Config, curves: pd.DataFrame) -> Figure:
    fig, ax = new_chart(
        cfg,
        "Cumulative default rate by issue quarter",
        "One line per quarter, coloured by year. Default month is estimated from the last payment.",
        X_LABEL,
        "Loans defaulted so far",
    )
    quarters = pd.to_datetime(curves["issue_quarter"])
    years = sorted(quarters.dt.year.unique())
    colours = dict(zip(years, COLOURS, strict=True))
    for quarter, line in curves.groupby(quarters):
        first = quarter.month == 1
        ax.plot(
            line["months_on_book"], line["cumulative_default_rate"], linewidth=1.8,
            color=colours[quarter.year], label=str(quarter.year) if first else None,
        )  # fmt: skip
    # Name only the highest and lowest quarters. The table holds the rest.
    last = curves[curves["months_on_book"] == curves["months_on_book"].max()]
    final = last["cumulative_default_rate"]
    for index in (final.idxmax(), final.idxmin()):
        quarter, rate = quarters[index], final[index]
        ax.annotate(
            f"{quarter.year} Q{quarter.quarter}\n{rate:.1%}",
            (last["months_on_book"][index], rate), xytext=(6, 0),
            textcoords="offset points", va="center", fontsize=8.5, color=INK,
        )  # fmt: skip
    _mark_term(ax, cfg["population"]["term_months"])
    ax.set_xlim(0, curves["months_on_book"].max())
    ax.set_ylim(bottom=0)
    ax.legend(title="Issue year", frameon=False, loc="upper left", labelcolor=INK)
    return fig


def timing_chart(cfg: Config, timing: pd.DataFrame) -> Figure:
    halfway = timing.loc[timing["cumulative_share"] >= 0.5, "months_on_book"].min()
    fig, ax = new_chart(
        cfg,
        "When defaults happen",
        f"Share of train defaults by estimated month. Half have happened by month {halfway}.",
        X_LABEL,
        "Share of all defaults",
    )
    ax.bar(timing["months_on_book"], timing["share_of_defaults"], width=0.8, color=COLOURS[0])
    _mark_term(ax, cfg["population"]["term_months"], offset=0.5)  # just after the month 36 bar
    ax.set_xlim(0, timing["months_on_book"].max() + 1)
    ax.yaxis.set_major_locator(MultipleLocator(0.01))  # whole percents, so labels don't repeat
    ax.set_ylim(0, timing["share_of_defaults"].max() * 1.12)
    return fig


def sql_variables(cfg: Config, last_month: dt.date) -> dict:
    train_from, train_to = cfg["splits"]["train"]
    return {
        "vintage_to": last_month,
        "train_from": train_from,
        "train_to": train_to,
        "term_months": cfg["population"]["term_months"],
        "months_from_last_payment_to_default": cfg["loss"]["months_from_last_payment_to_default"],
    }


def vintage(cfg: Config) -> dict:
    """Build the vintage tables and charts. Return row counts for the manifest."""
    variables = sql_variables(cfg, last_month=cfg["splits"]["tune"][1])  # before the locked period
    with connect(cfg) as con:
        run_sql(con, "04_vintage.sql", variables)
        reports = write_reports(con, cfg, REPORTS)

    check = reports["rpt_vintage_check"]
    broken = check.loc[check["status"] != "pass", "issue_quarter"]
    if len(broken):
        names = ", ".join(str(quarter)[:10] for quarter in broken)
        raise StopRule(f"Vintage curves don't match their default rates: {names}")

    charts = {
        "vintage_curves.png": vintage_chart(cfg, reports["rpt_vintage"]),
        "default_timing.png": timing_chart(cfg, reports["rpt_default_timing"]),
    }
    save_charts(cfg, charts)
    return {
        "loans": int(check["loans"].sum()),
        "quarters": len(check),
        "train_defaults": int(reports["rpt_default_timing"]["defaults"].sum()),
    }
