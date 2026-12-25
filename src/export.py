"""M8: aggregated tables for Power BI. No table here has one row per loan."""

import numpy as np
import pandas as pd

from src.config import Config
from src.db import StopRule, connect, run_sql
from src.loss import portfolio
from src.vintage import sql_variables

OTHER = "other"  # already a LendingClub purpose. Small cells are added to it
FACTS = {
    "loans": "size", "funded_amount": "funded_amnt", "defaults": "default_flag", "sum_pd": "pd",
    "realised_loss": "realised_loss", "ecl_12m_base": "ecl_12m_base",
    "ecl_life_base": "ecl_life_base", "ecl_life_mild": "ecl_life_mild",
    "ecl_life_severe": "ecl_life_severe", "ecl_life_weighted": "ecl_life_weighted",
}  # fmt: skip

DICTIONARY = {
    "quarter_key": "Issue quarter, such as 2014Q3",
    "quarter_label": "Issue quarter for display",
    "sort_order": "Order for charts and slicers",
    "split": "train, tune or oot (out of time). early is before train. "
    "part train means only some of the quarter's loans are in train",
    "band_key": "Score band. 1 is the riskiest",
    "band_label": "Score band for display",
    "min_score": "Lowest score in the band. Blank for the riskiest band",
    "max_score": "The band's scores are below this. Blank for the safest band",
    "purpose_key": "Loan purpose as recorded by LendingClub",
    "purpose_label": "Loan purpose for display",
    "loans": "Number of loans",
    "funded_amount": "Amount lent, US dollars",
    "defaults": "Loans that defaulted within their life",
    "sum_pd": "Sum of predicted lifetime PDs. Divide by loans for the average",
    "realised_loss": "Unpaid principal minus net recoveries, US dollars",
    "ecl_12m_base": "Expected loss from defaults in months 1 to 12, base scenario",
    "ecl_life_base": "Expected loss over 36 months, base scenario",
    "ecl_life_mild": "Expected loss over 36 months, mild stress. Illustrative",
    "ecl_life_severe": "Expected loss over 36 months, severe stress. Illustrative",
    "ecl_life_weighted": "Lifetime expected loss weighted across the three scenarios",
    "months_on_book": "Months since issue",
    "cohort_loans": "Loans issued in the quarter. Repeats on every month",
    "cumulative_defaults": "Loans that have defaulted by this month",
    "cutoff_pd": "Loans with a PD at or below this are approved",
    "approval_rate": "Share of loans approved. LendingClub had already approved all of them",
    "default_rate": "Default rate among approved loans",
    "net_return": "Payments minus collection fees minus amount lent, before funding costs",
    "random_loss": "Loss if the same number of loans were declined at random",
    "loss_reduction": "Share of realised loss avoided, against approving every loan",
    "random_loss_reduction": "Share of loss avoided by declining the same number at random",
    "return_change": "Change in net return against approving every loan, before funding costs",
    "declined_return": "Net return per dollar lent on the declined loans, before funding costs",
    "model": "Scorecard, Grade only, XGBoost, or a difference between two of them",
    "metric": "auc, gini, ks or brier",
    "value": "Measured value",
    "ci_low": "Lower end of the 95% bootstrap interval",
    "ci_high": "Upper end of the 95% bootstrap interval",
}


def portfolio_fact(rows: pd.DataFrame, min_loans: int) -> pd.DataFrame:
    """Sums by quarter, band and purpose. Small cells join the "other" purpose."""
    keys = ["quarter", "band", "purpose"]
    sizes = rows.groupby(keys)["pd"].transform("size")
    cells = rows.assign(purpose=rows["purpose"].where(sizes >= min_loans, OTHER)).groupby(keys)
    table = pd.DataFrame(
        {
            name: cells.size() if source == "size" else cells[source].sum()
            for name, source in FACTS.items()
        }
    ).reset_index()
    return table.rename(columns={k: f"{k}_key" for k in keys})


def _split_of(cfg: Config, quarter: pd.Period) -> str:
    for name in ("oot", "tune", "train"):
        if quarter.end_time.date() >= cfg["splits"][name][0]:
            # Train starts part way through a quarter.
            partial = quarter.start_time.date() < cfg["splits"]["train"][0]
            return "part train" if partial else name
    return "early"


def _label(purpose: str) -> str:
    return purpose.replace("_", " ").capitalize()


def export(cfg: Config) -> dict:
    parts = {split: portfolio(cfg, split) for split in ("tune", "oot")}
    fact = pd.concat(
        [portfolio_fact(rows, cfg["export"]["min_cell_loans"]) for rows in parts.values()],
        ignore_index=True,
    )
    # The locked period is open by now, so the curves can cover every quarter.
    with connect(cfg) as con:
        run_sql(con, "04_vintage.sql", sql_variables(cfg, last_month=cfg["splits"]["oot"][1]))
        curves = con.execute("""
            SELECT issue_quarter, months_on_book, cohort_loans, cumulative_defaults
            FROM rpt_vintage ORDER BY ALL""").df()
        bad = con.execute("SELECT count(*) FROM rpt_vintage_check WHERE status <> 'pass'")
        if bad.fetchone()[0]:
            raise StopRule("Vintage curves don't match their default rates")
    quarters = pd.to_datetime(curves["issue_quarter"]).dt.to_period("Q")
    curves.insert(0, "quarter_key", quarters.astype(str))

    reports = cfg.path("reports") / "tables"
    cuts = pd.concat(
        pd.read_csv(reports / f"cutoff_{split}.csv").assign(split=split) for split in parts
    )
    edges = [np.nan, *parts["oot"].attrs["band_edges"], np.nan]
    count = len(edges) - 1
    ends = {1: " (riskiest)", count: " (safest)"}
    listed = sorted(quarters.unique())
    tables = {
        "dim_quarter": pd.DataFrame(
            {
                "quarter_key": str(q), "quarter_label": f"{q.year} Q{q.quarter}",
                "sort_order": i, "split": _split_of(cfg, q),
            }
            for i, q in enumerate(listed, start=1)
        ),
        "dim_band": pd.DataFrame(
            {
                "band_key": b, "band_label": f"Band {b}{ends.get(b, '')}",
                "min_score": edges[b - 1], "max_score": edges[b], "sort_order": b,
            }
            for b in range(1, count + 1)
        ),
        "dim_purpose": pd.DataFrame(
            {"purpose_key": p, "purpose_label": _label(p)} for p in sorted({*fact["purpose_key"]})
        ),
        "fact_portfolio": fact,
        "fact_vintage": curves.drop(columns="issue_quarter"),
        "fact_cutoff": cuts[["split", "cutoff_pd", "approval_rate", "default_rate",
                             "realised_loss", "net_return", "random_loss", "loss_reduction",
                             "random_loss_reduction", "return_change", "declined_return"]],
        "fact_metrics": pd.read_csv(reports / "model_metrics.csv"),
    }  # fmt: skip
    dictionary = pd.DataFrame(
        {"table": name, "column": column, "meaning": DICTIONARY[column]}
        for name, table in tables.items()
        for column in table
    )
    folder = cfg.path("reports") / "powerbi"
    folder.mkdir(parents=True, exist_ok=True)
    for name, table in {**tables, "data_dictionary": dictionary}.items():
        table.to_csv(folder / f"{name}.csv", index=False, lineterminator="\n")

    headline = _headline(cfg, tables)
    headline.to_csv(reports / "powerbi_reconciliation.csv", index=False, lineterminator="\n")
    if not np.allclose(headline["from_reports"], headline["from_powerbi_tables"]):
        raise StopRule("The Power BI tables don't match the reports")
    return {name: len(table) for name, table in tables.items()}


def _headline(cfg: Config, tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The five out-of-time numbers to check again in Power BI, from the reports
    and from the exported tables. This checks the export, not the loss calculation itself."""
    folder = cfg.path("reports") / "tables"
    splits = pd.read_csv(folder / "split_summary.csv").set_index("split").loc["oot"]
    totals = pd.read_csv(folder / "ecl_summary.csv").set_index("measure")["amount"]
    backtest = pd.read_csv(folder / "loss_backtest.csv").set_index("dimension")
    chosen = cfg["cutoff"]["chosen_pd"]
    groups = pd.read_csv(folder / "cutoff_groups.csv")
    homes = groups[groups["dimension"] == "Home ownership"]

    quarters = tables["dim_quarter"].set_index("quarter_key")["split"]
    facts = tables["fact_portfolio"]
    facts = facts[facts["quarter_key"].map(quarters) == "oot"]
    cuts = tables["fact_cutoff"]
    cut = cuts[(cuts["split"] == "oot") & (cuts["cutoff_pd"] == chosen)].iloc[0]
    rows = [
        ("Loans", splits["loans"], facts["loans"].sum()),
        ("Default rate", splits["default_rate"], facts["defaults"].sum() / facts["loans"].sum()),
        ("Lifetime ECL, base", totals["ecl_life_base"], facts["ecl_life_base"].sum()),
        ("Realised loss", backtest.loc["Overall", "realised_loss"], facts["realised_loss"].sum()),
        ("Approval rate at the cut-off",
         np.average(homes["approval_rate"], weights=homes["loans"]), cut["approval_rate"]),
    ]  # fmt: skip
    return pd.DataFrame(rows, columns=["number", "from_reports", "from_powerbi_tables"])
