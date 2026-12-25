import numpy as np
import pandas as pd
import pytest

from src.cutoff import against_lender, tradeoff

ROWS = pd.DataFrame({
    "pd": [0.05, 0.10, 0.20, 0.30],
    "funded_amnt": [1000, 1000, 1000, 3000],
    "default_flag": [0, 0, 1, 1],
    "realised_loss": [0, 0, 400, 600],
    "net_return": [100, 150, -300, -450],
})  # fmt: skip


def test_tradeoff_by_hand():
    row = tradeoff(ROWS, [0.10], draws=4000, seed=1).iloc[0]
    assert row["approval_rate"] == 0.5  # a PD equal to the cut-off is approved
    assert row["approval_rate_amount"] == pytest.approx(1 / 3)
    assert (row["default_rate"], row["realised_loss"], row["net_return"]) == (0, 0, 250)
    assert row["loss_reduction"] == 1
    assert row["declined_return"] == pytest.approx(-750 / 4000)
    # Approving half of the loans at random keeps half of the loss on average.
    assert row["random_loss"] == pytest.approx(500, rel=0.03)
    assert row["beyond_volume"] == pytest.approx(0.5, abs=0.02)


def test_band_return_covers_only_the_added_loans():
    table = tradeoff(ROWS, [0.10, 0.20, 1.0], draws=2, seed=1)
    assert table["band_return"].tolist() == pytest.approx([250 / 2000, -300 / 1000, -450 / 3000])


def test_approving_everyone_changes_nothing():
    row = tradeoff(ROWS, [1.0], draws=5, seed=1).iloc[0]
    assert (row["approval_rate"], row["loss_reduction"], row["return_change"]) == (1, 0, 0)
    assert row["random_loss"] == pytest.approx(1000)
    assert row["beyond_volume"] == pytest.approx(0)


def test_approving_nobody_is_allowed():
    row = tradeoff(ROWS, [0.01], draws=5, seed=1).iloc[0]
    assert row["approved"] == 0
    assert np.isnan(row["default_rate"])


def test_each_rating_approves_the_same_number():
    # The first rating declines the two bad loans. The second gets the order backwards.
    table = against_lender(ROWS, {"Right": ROWS["pd"], "Wrong": -ROWS["pd"]}, approved=2, seed=1)
    assert table["loss_reduction"].tolist() == pytest.approx([1, 0])
    assert table["return_change"].tolist() == pytest.approx([250 / -500 - 1, -750 / -500 - 1])
