import numpy as np
import pandas as pd
import pytest

from src.config import load_config
from src.features import to_bands
from src.loss import (
    LgdModel,
    exposure,
    fold_timing,
    loss_gap,
    realised_lgd,
    scheduled_balance,
    stress_pd,
)


def test_ecl_matches_the_worked_example_in_the_spec():
    # 10,000 at 12% for 36 months, PD 15%, LGD 90%, defaults even over months 4 to 36.
    timing = np.r_[np.zeros(3), np.full(33, 1 / 33)]
    held = exposure(np.array([10_000]), np.array([12.0]), timing, delay=4)
    assert 0.15 * 0.90 * held["first_year"][0] == pytest.approx(308.33, abs=0.005)
    assert 0.15 * 0.90 * held["lifetime"][0] == pytest.approx(679.65, abs=0.005)


def test_balance_falls_from_the_amount_to_zero():
    balances = [scheduled_balance(10_000, 12.0, 36, k) for k in range(37)]
    assert balances[0] == pytest.approx(10_000)
    assert balances[36] == pytest.approx(0, abs=1e-6)
    assert (np.diff(balances) < 0).all()
    # The first payment of 332.14 covers 100.00 of interest and 232.14 of principal.
    assert balances[1] == pytest.approx(9767.86, abs=0.01)


def test_late_defaults_move_into_the_last_month():
    timing = pd.DataFrame(
        {"months_on_book": [0, 4, 36, 40], "share_of_defaults": [0, 0.5, 0.2, 0.3]}
    )
    folded = fold_timing(timing, 36)
    assert len(folded) == 36
    assert folded[[3, 35]] == pytest.approx([0.5, 0.5])
    assert folded.sum() == pytest.approx(1)


def test_zero_interest_is_rejected():
    with pytest.raises(ValueError, match="above zero"):
        exposure(np.array([1000]), np.array([0.0]), np.ones(36) / 36, 4)


def test_stress_multiplies_odds():
    assert stress_pd(np.array([0.2, 0.999]), 2)[0] == pytest.approx(1 / 3)
    assert stress_pd(np.array([0.999]), 1000)[0] < 1


def test_realised_lgd_by_hand():
    outcomes = pd.DataFrame({
        "realised_ead": [1000, 0, 500, 200, np.nan],
        "recoveries": [200, 0, 900, 0, 0],
        "collection_recovery_fee": [50, 0, 0, 0, 0],
    })  # fmt: skip
    losses, counts = realised_lgd(outcomes)
    assert losses["lgd"].tolist() == pytest.approx([0.85, 0, 1])
    assert counts == {"defaults": 4, "excluded_no_exposure": 1, "limited_to_0_or_1": 1}


def test_unknown_lgd_segment_uses_the_overall_average():
    model = LgdModel(0.9, {("5,000 or less", "car"): 0.7})
    X = pd.DataFrame({"loan_amnt": [5000, 5001, 100], "purpose": ["car", "car", "boat"]})
    assert model.predict(X, [5000]).tolist() == [0.7, 0.9, 0.9]


def test_bands_include_their_upper_limit():
    found = to_bands(pd.Series([5000, 5000.5, 10_000, 10_001]), [5000, 10_000])
    assert found.astype(str).tolist() == [
        "5,000 or less", "5,001 to 10,000", "5,001 to 10,000", "Over 10,000"
    ]  # fmt: skip


def test_loss_effects_add_up_to_the_gap():
    rows = pd.DataFrame({
        "default_flag": [1, 0], "expected_ead": [100, 100], "lgd": [0.9, 0.9],
        "predicted_loss": [18, 18], "realised_ead": [80, 0], "realised_loss": [76, 0],
    })  # fmt: skip
    amounts = loss_gap(rows)["amount"].tolist()
    assert amounts == pytest.approx([36 - 90, 90 - 72, 72 - 76, 36 - 76])
    assert sum(amounts[:3]) == pytest.approx(amounts[3])


def test_scenarios_are_ordered():
    found = load_config()["loss"]["scenarios"]
    assert found["base"]["odds_multiplier"] < found["mild"]["odds_multiplier"]
    assert found["mild"]["odds_multiplier"] < found["severe"]["odds_multiplier"]
