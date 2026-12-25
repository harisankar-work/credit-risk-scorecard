import math

import numpy as np
import pandas as pd
import pytest

from src.binning import MISSING, RARE, fit_categorical, fit_numeric, woe_table
from src.config import load_config
from src.fixture import build_fixture

SETTINGS = {"starting_groups": 20, "max_bins": 6, "min_bin_share": 0.05}


def series(values, name="x"):
    return pd.Series(values, name=name)


def loans_from(counts):
    """Expand {value: (loans, defaults)} into one row per loan."""
    values, target = [], []
    for value, (loans, defaults) in counts.items():
        values += [value] * loans
        target += [1] * defaults + [0] * (loans - defaults)
    return series(values), pd.Series(target)


def random_loans(seed, shape):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=4000)
    log_odds = {"rising": x, "falling": -x, "noise": 0 * x, "u_shape": x**2 - 1}[shape] - 1.7
    values = np.where(rng.random(4000) < 0.03, np.nan, x)
    return series(values), pd.Series((rng.random(4000) < 1 / (1 + np.exp(-log_odds))).astype(int))


def test_woe_and_iv_match_a_hand_worked_example():
    # 800 goods and 200 bads. Bin 1 holds 1/2 of goods and 1/4 of bads. Bin 2 holds the rest.
    table = woe_table([450, 550], [50, 150])
    assert table["woe"].tolist() == pytest.approx([math.log(2), math.log(2 / 3)])
    assert table["iv"].tolist() == pytest.approx([0.25 * math.log(2), -0.25 * math.log(2 / 3)])
    assert table["default_rate"].tolist() == pytest.approx([50 / 450, 150 / 550])


def test_numeric_bins_merge_a_known_break_in_the_order():
    # 20% then 10% breaks the rise, so values 2 and 3 pool to 15%.
    x, y = loans_from({1: (100, 5), 2: (100, 20), 3: (100, 10), 4: (100, 40)})
    fitted = fit_numeric(x, y, SETTINGS)
    assert fitted.edges.tolist() == [1, 3]
    assert fitted.table["bin"].tolist() == ["<= 1", "1 to 3", "> 3", MISSING]
    assert fitted.table["loans"].tolist() == [100, 200, 100, 0]
    assert fitted.table["default_rate"].tolist()[:3] == pytest.approx([0.05, 0.15, 0.40])


@pytest.mark.parametrize("shape", ["rising", "falling", "noise", "u_shape"])
@pytest.mark.parametrize("seed", range(5))
def test_numeric_bins_always_follow_the_rules(seed, shape):
    x, y = random_loans(seed, shape)
    fitted = fit_numeric(x, y, SETTINGS)
    bins = fitted.table.iloc[:-1]
    steps = np.diff(bins["default_rate"])
    assert (steps > 0).all() or (steps < 0).all()
    assert len(bins) <= SETTINGS["max_bins"]
    assert (bins["share"] >= SETTINGS["min_bin_share"]).all()
    assert (bins["defaults"] > 0).all()
    assert (bins["defaults"] < bins["loans"]).all()
    assert fitted.table["loans"].sum() == len(x)
    assert fitted.table["defaults"].sum() == y.sum()
    assert np.isfinite(fitted.table["woe"]).all()
    if shape in ("rising", "falling"):
        assert (steps > 0).all() == (shape == "rising")
        assert len(bins) >= 3


def test_a_group_without_defaults_joins_its_neighbour():
    x, y = loans_from({1: (100, 0), 2: (100, 10), 3: (100, 40)})
    fitted = fit_numeric(x, y, SETTINGS)
    assert fitted.edges.tolist() == [2]
    assert fitted.one_sided


@pytest.mark.parametrize("fit", [fit_numeric, fit_categorical])
def test_a_leak_is_flagged_even_though_its_iv_is_zero(fit):
    # Every loan with value 1 defaulted, as a column recorded after default would show.
    x, y = loans_from({"0": (910, 60), "1": (90, 90)})
    fitted = fit(x, y, SETTINGS)
    assert fitted.iv == 0
    assert fitted.one_sided


@pytest.mark.parametrize("fit", [fit_numeric, fit_categorical])
def test_a_leak_through_missing_values_is_flagged(fit):
    x, y = loans_from({"1": (400, 20), "2": (400, 80), None: (90, 90)})
    fitted = fit(x, y, SETTINGS)
    assert fitted.table["woe"].iloc[-1] == 0
    assert fitted.one_sided


@pytest.mark.parametrize("fit", [fit_numeric, fit_categorical])
def test_ordinary_and_tiny_groups_are_not_flagged(fit):
    x, y = loans_from({"1": (400, 20), "2": (400, 80), "3": (10, 10)})
    assert not fit(x, y, SETTINGS).one_sided


def test_extra_bins_are_merged_where_least_iv_is_lost():
    x, y = loans_from({1: (100, 5), 2: (100, 6), 3: (100, 20), 4: (100, 45)})
    assert fit_numeric(x, y, SETTINGS | {"max_bins": 3}).edges.tolist() == [2, 3]


def test_missing_values_get_their_own_bin():
    x, y = loans_from({1.0: (100, 5), 2.0: (100, 20), np.nan: (50, 25)})
    fitted = fit_numeric(x, y, SETTINGS)
    last = fitted.table.iloc[-1]
    assert (last["bin"], last["loans"], last["defaults"]) == (MISSING, 50, 25)
    assert fitted.transform(series([np.nan])) == pytest.approx([last["woe"]])
    assert last["woe"] < 0  # half of them defaulted, so riskier than average


def test_missing_only_after_training_scores_as_average():
    x, y = loans_from({1: (100, 5), 2: (100, 20)})
    assert fit_numeric(x, y, SETTINGS).transform(series([np.nan])).tolist() == [0.0]


def test_scoring_uses_train_bins_and_does_not_change_them():
    x, y = random_loans(0, "rising")
    fitted = fit_numeric(x, y, SETTINGS)
    table, edges = fitted.table.copy(), fitted.edges.copy()
    scores = fitted.transform(series([-1e9, edges[0], np.nextafter(edges[0], 9), 1e9]))
    woe = table["woe"].tolist()
    assert scores.tolist() == [woe[0], woe[0], woe[1], woe[-2]]  # upper limits are included
    pd.testing.assert_frame_equal(fitted.table, table)
    assert (fitted.edges == edges).all()


def test_table_counts_match_the_assigned_bins():
    x, y = random_loans(1, "falling")
    fitted = fit_numeric(x, y, SETTINGS)
    assert np.bincount(fitted.assign(x)).tolist() == fitted.table["loans"].tolist()


def test_one_value_gives_one_bin_with_no_iv():
    x, y = loans_from({7: (100, 20)})
    fitted = fit_numeric(x, y, SETTINGS)
    assert fitted.table["bin"].tolist() == ["All values", MISSING]
    assert fitted.iv == 0


def test_categories_are_grouped_and_sorted_by_risk():
    counts = {"car": (400, 20), "home": (400, 80), "boat": (10, 2), "farm": (30, 12), "": (60, 6)}
    x, y = loans_from(counts)
    fitted = fit_categorical(x, y, SETTINGS)
    # The two rare ones hold 40 of 900 loans, still under 5%, so they join "home".
    assert fitted.table["bin"].tolist() == ["car", f"home, {RARE}", MISSING]
    assert fitted.table["loans"].tolist() == [400, 440, 60]
    assert np.bincount(fitted.assign(x)).tolist() == [400, 440, 60]
    # A new category is treated like the rare ones. A blank is missing.
    assert fitted.assign(series(["boat", "never seen", "", None])).tolist() == [1, 1, 2, 2]


def test_unseen_category_without_a_rare_group_scores_as_average():
    x, y = loans_from({"car": (100, 5), "home": (100, 20)})
    fitted = fit_categorical(x, y, SETTINGS)
    assert fitted.transform(series(["never seen"])).tolist() == [0.0]


def test_too_many_categories_are_reduced():
    x, y = loans_from({f"c{i}": (100, 5 + 5 * i) for i in range(9)})
    bins = fit_categorical(x, y, SETTINGS).table.iloc[:-1]
    assert len(bins) == SETTINGS["max_bins"]
    assert (np.diff(bins["default_rate"]) > 0).all()


@pytest.mark.parametrize("fit", [fit_numeric, fit_categorical])
@pytest.mark.parametrize(
    ("values", "target", "message"),
    [
        ([1, 2], [0], "different lengths"),
        ([1, 2], [0, 2], "only 0 and 1"),
        ([1, 2], [0, None], "only 0 and 1"),
        ([1, 2], [0, 0], "both good and bad"),
        ([None, None], [0, 1], "no values to bin"),
    ],
)
def test_bad_inputs_fail_clearly(fit, values, target, message):
    with pytest.raises(ValueError, match=message):
        fit(series(values), pd.Series(target), SETTINGS)


def test_works_on_the_synthetic_loans_with_project_settings(tmp_path):
    cfg = load_config(sample=True)
    build_fixture(cfg, tmp_path / "loans.csv")
    loans = pd.read_csv(tmp_path / "loans.csv")
    loans = loans[loans["loan_status"].isin(["Fully Paid", "Charged Off", "Default"])]
    target = (loans["loan_status"] != "Fully Paid").astype(int)

    fico = fit_numeric(loans["fico_range_low"], target, cfg["scorecard"])
    assert (np.diff(fico.table["woe"].iloc[:-1]) > 0).all()  # a higher score is safer
    assert fico.iv > cfg["scorecard"]["min_iv"]
    purpose = fit_categorical(loans["purpose"], target, cfg["scorecard"])
    assert np.isfinite(purpose.transform(loans["purpose"])).all()
