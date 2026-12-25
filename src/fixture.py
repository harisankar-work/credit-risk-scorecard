"""Synthetic loans in the raw file's column names and text formats.

The numbers here only make the fake loans look plausible. They are not estimates of
anything, and no result from this file belongs in a report about real loans.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from src.config import Config

# Raw source columns the project needs, grouped as in docs/DATA_SPEC.md.
RAW_COLUMNS = [
    # Identity and population filters
    "id", "issue_d", "term", "loan_status", "application_type",
    # Allowed features, before the two derived ones are calculated
    "loan_amnt", "purpose", "annual_inc", "emp_length", "home_ownership",
    "verification_status", "fico_range_low", "dti", "revol_bal", "revol_util", "bc_util",
    "tot_cur_bal", "total_bc_limit", "earliest_cr_line", "open_acc", "total_acc", "mort_acc",
    "inq_last_6mths", "acc_open_past_24mths", "mths_since_recent_inq", "delinq_2yrs",
    "pub_rec", "mths_since_last_delinq", "percent_bc_gt_75",
    # Comparison only
    "grade", "sub_grade", "int_rate", "installment",
    # Outcomes, for loss work
    "funded_amnt", "total_pymnt", "total_rec_prncp", "total_rec_int", "total_rec_late_fee",
    "recoveries", "collection_recovery_fee", "last_pymnt_d",
]  # fmt: skip

# Extra rows added to the base loans. Each loan here has exactly one oddity.
PLANTED = {
    "footer": 2,
    "duplicate": 25,
    "term_60": 300,
    "joint": 40,
    "unmatured": 120,
    "policy_exception": 30,
    "unresolved": 10,  # one per month at most, to stay under the 1% stop rule
    "null_last_payment": 10,  # defaulted without paying. Stays in the population
}
UNMATURED_ISSUE = "2018-01"
SNAPSHOT = "2019-03"

PURPOSES = ["debt_consolidation", "credit_card", "home_improvement", "other", "small_business"]
PURPOSE_SHARES = [0.58, 0.22, 0.07, 0.10, 0.03]
EMP_LENGTHS = ["< 1 year", "1 year", "3 years", "5 years", "10+ years", ""]


def _month_text(months: np.ndarray) -> np.ndarray:
    return pd.DatetimeIndex(months.astype("datetime64[ns]")).strftime("%b-%Y").to_numpy(object)


def _groups_and_months(cfg: Config, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Give every loan a group (base or one planted oddity) and an issue month."""
    window = np.arange(
        np.datetime64(cfg["population"]["issue_from"], "M"),
        np.datetime64(cfg["population"]["issue_to"], "M") + np.timedelta64(1, "M"),
    )
    n_base = cfg["fixture"]["base_loans"]
    groups, months = [np.full(n_base, "base", object)], [window[np.arange(n_base) % len(window)]]
    for name, count in PLANTED.items():
        if name in ("footer", "duplicate"):
            continue
        if name == "unmatured":
            month = np.full(count, np.datetime64(UNMATURED_ISSUE, "M"))
        else:
            # Unresolved loans get different months. The others can share.
            month = rng.choice(window, count, replace=name != "unresolved")
        groups.append(np.full(count, name, object))
        months.append(month)
    return np.concatenate(groups), np.concatenate(months)


def _features(
    n: int, issue: np.ndarray, rng: np.random.Generator
) -> tuple[pd.DataFrame, np.ndarray]:
    """Application fields, plus each loan's true log-odds of default."""
    fico = np.clip(660 + 5 * np.round(rng.gamma(2.0, 18.0, n) / 5), 660, 845).astype(int)
    income = np.round(rng.lognormal(11.05, 0.5, n), -2)
    amount = 25 * np.round(np.clip(income * rng.beta(2, 7, n), 1000, 35000) / 25)
    dti = np.clip(rng.normal(17, 8, n), 0, 39.99)
    revol_util = np.clip(rng.normal(56, 23, n) - (fico - 695) * 0.35, 0, 100)
    bc_util = np.clip(revol_util + rng.normal(6, 12, n), 0, 100)
    limit = np.round(rng.lognormal(9.6, 0.8, n), -2)
    inquiries = rng.poisson(0.7, n)
    recent_accounts = rng.poisson(4.3, n)
    open_accounts = 3 + rng.poisson(8, n)
    credit_age = rng.integers(40, 420, n)
    purpose = rng.choice(PURPOSES, n, p=PURPOSE_SHARES)

    log_odds = (
        -2.05
        - 0.011 * (fico - 695)
        + 0.022 * (dti - 17)
        + 0.006 * (bc_util - 60)
        + 0.14 * inquiries
        + 0.07 * (recent_accounts - 4)
        + 2.2 * (amount / income - 0.2)
        - 0.35 * np.log(income / 63000)
        + 0.5 * (purpose == "small_business")
    )

    def with_blanks(values: np.ndarray, share: float) -> np.ndarray:
        return np.where(rng.random(n) < share, "", values.astype(str)).astype(object)

    frame = pd.DataFrame(
        {
            "loan_amnt": amount.astype(int).astype(str),
            "purpose": purpose,
            "annual_inc": income.astype(int).astype(str),
            "emp_length": rng.choice(EMP_LENGTHS, n, p=[0.08, 0.07, 0.22, 0.24, 0.34, 0.05]),
            "home_ownership": rng.choice(["MORTGAGE", "RENT", "OWN"], n, p=[0.48, 0.42, 0.10]),
            "verification_status": rng.choice(
                ["Verified", "Source Verified", "Not Verified"], n, p=[0.32, 0.34, 0.34]
            ),
            "fico_range_low": fico.astype(str),
            "dti": [f"{value:.2f}" for value in dti],
            "revol_bal": np.round(limit * revol_util / 100).astype(int).astype(str),
            "revol_util": [f"{value:.1f}%" for value in revol_util],
            "bc_util": with_blanks(np.round(bc_util, 1), 0.01),
            "tot_cur_bal": np.round(rng.lognormal(11.2, 1.0, n)).astype(int).astype(str),
            "total_bc_limit": limit.astype(int).astype(str),
            "earliest_cr_line": _month_text(issue - credit_age),
            "open_acc": open_accounts.astype(str),
            "total_acc": (open_accounts + rng.poisson(13, n)).astype(str),
            "mort_acc": rng.poisson(1.7, n).astype(str),
            "inq_last_6mths": inquiries.astype(str),
            "acc_open_past_24mths": recent_accounts.astype(str),
            "mths_since_recent_inq": with_blanks(rng.integers(0, 25, n), 0.10),
            "delinq_2yrs": rng.poisson(0.3, n).astype(str),
            "pub_rec": rng.poisson(0.2, n).astype(str),
            "mths_since_last_delinq": with_blanks(rng.integers(1, 84, n), 0.50),
            "percent_bc_gt_75": with_blanks(np.round(bc_util * rng.uniform(0.5, 1, n), 1), 0.01),
        }
    )
    return frame, log_odds


def _outcomes(
    group: np.ndarray,
    issue: np.ndarray,
    amount: np.ndarray,
    rate: np.ndarray,
    log_odds: np.ndarray,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Final status and payments. Total paid equals its four parts, to the cent."""
    n = len(group)
    term = np.where(group == "term_60", 60, 36)
    # Months between issue and the snapshot, so no payment is dated after it.
    available = (np.datetime64(SNAPSHOT, "M") - issue).astype(int)

    is_open = np.isin(group, ["unmatured", "unresolved"])
    no_payment = group == "null_last_payment"
    default = (rng.random(n) < 1 / (1 + np.exp(-log_odds))) | no_payment
    default &= ~is_open

    paid_months = np.where(default, rng.integers(1, 31, n), rng.integers(4, term + 1))
    paid_months = np.where(is_open, term - 1, paid_months)
    paid_months = np.where(no_payment, 0, np.minimum(paid_months, available))

    monthly = rate / 1200
    growth = (1 + monthly) ** term
    instalment = np.round(amount * monthly * growth / (growth - 1), 2)
    balance = amount * (growth - (1 + monthly) ** paid_months) / (growth - 1)
    scheduled = np.round(amount - balance, 2)
    interest = np.round(np.maximum(instalment * paid_months - scheduled, 0), 2)
    principal = np.where(default | is_open, scheduled, amount)  # the rest repaid in full
    late_fee = np.where((rng.random(n) < 0.03) & ~no_payment, 15.0, 0.0)
    recovered = default & (rng.random(n) < 0.6) & ~no_payment
    recoveries = np.where(
        recovered, np.round((amount - principal) * rng.uniform(0.02, 0.35, n), 2), 0.0
    )
    fee = np.round(recoveries * 0.18, 2)
    total = principal + interest + late_fee + recoveries

    status = np.where(default, "Charged Off", "Fully Paid").astype(object)
    status[default & (rng.random(n) < 0.02)] = "Default"
    policy = group == "policy_exception"
    prefix = "Does not meet the credit policy. Status:"
    status[policy] = np.where(default[policy], prefix + "Charged Off", prefix + "Fully Paid")
    status[group == "unmatured"] = "Current"
    status[group == "unresolved"] = "Late (31-120 days)"

    def money(values: np.ndarray) -> list[str]:
        return [f"{value:.2f}" for value in values]

    return pd.DataFrame(
        {
            "term": [f" {months} months" for months in term],
            "loan_status": status,
            "application_type": np.where(group == "joint", "Joint App", "Individual"),
            "installment": money(instalment),
            "funded_amnt": amount.astype(int).astype(str),
            "total_pymnt": money(total),
            "total_rec_prncp": money(principal),
            "total_rec_int": money(interest),
            "total_rec_late_fee": money(late_fee),
            "recoveries": money(recoveries),
            "collection_recovery_fee": money(fee),
            "last_pymnt_d": np.where(paid_months == 0, "", _month_text(issue + paid_months)),
        }
    )


def build_fixture(cfg: Config, path: Path) -> dict:
    """Write the synthetic raw CSV and return the row counts M1's waterfall must match."""
    rng = np.random.default_rng(cfg["seed"])
    group, issue = _groups_and_months(cfg, rng)
    n = len(group)
    features, log_odds = _features(n, issue, rng)

    # The lender's grade sees the true risk with some noise, as a rival model would.
    rank = pd.Series(log_odds + rng.normal(0, 0.5, n)).rank(pct=True, method="first").to_numpy()
    sub_grade = np.minimum((rank * 35).astype(int), 34)
    rate = np.round(6 + sub_grade * 0.6 + rng.uniform(0, 0.4, n), 2)
    grade = np.array(list("ABCDEFG"))[sub_grade // 5]

    amount = features["loan_amnt"].astype(float).to_numpy()
    loans = pd.concat([features, _outcomes(group, issue, amount, rate, log_odds, rng)], axis=1)
    loans["id"] = (1_000_000 + rng.permutation(n)).astype(str)
    loans["issue_d"] = _month_text(issue)
    loans["grade"] = grade
    loans["sub_grade"] = [f"{g}{s % 5 + 1}" for g, s in zip(grade, sub_grade, strict=True)]
    loans["int_rate"] = [f" {value:.2f}%" for value in rate]

    copies = rng.choice(np.flatnonzero(group == "base"), PLANTED["duplicate"], replace=False)
    loans = pd.concat([loans, loans.iloc[copies]], ignore_index=True)
    loans = loans.iloc[rng.permutation(len(loans))]
    footer = pd.DataFrame(
        {"id": [f"Total amount funded in policy code {i + 1}: 0" for i in range(PLANTED["footer"])]}
    )
    loans = pd.concat([loans, footer], ignore_index=True)[RAW_COLUMNS]

    path.parent.mkdir(parents=True, exist_ok=True)
    loans.to_csv(path, index=False, lineterminator="\n", encoding="utf-8")

    return {
        "rows_in": len(loans),
        "removed": {  # in the filter order set by docs/DATA_SPEC.md
            "valid_unique_id": PLANTED["footer"] + PLANTED["duplicate"],
            "term": PLANTED["term_60"],
            "individual": PLANTED["joint"],
            "issue_window": PLANTED["unmatured"],
            "credit_policy": PLANTED["policy_exception"],
            "known_status": PLANTED["unresolved"],
        },
        "rows_out": cfg["fixture"]["base_loans"] + PLANTED["null_last_payment"],
    }
