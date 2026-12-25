import dataclasses
import datetime as dt

import pandas as pd
import pytest

from src import vintage as module
from src.config import load_config
from src.db import StopRule, connect
from src.fixture import build_fixture
from src.ingest import ingest
from src.vintage import REPORTS, vintage

# issue month, grade, amount, interest rate, default flag, last payment month.
# The last three loans fall in the locked out-of-time period.
LOANS = [
    ("2012-01-01", "A", 1000, 6.0, 1, "2012-03-01"),  # two payments, so default in month 6
    ("2012-02-01", "A", 2000, 8.0, 1, None),  # never paid, so default in month 4
    ("2012-03-01", "B", 3000, 10.0, 0, "2015-03-01"),
    ("2012-03-01", "B", 4000, 12.0, 0, "2013-03-01"),
    ("2014-06-01", "B", 5000, 14.0, 1, "2017-06-01"),  # paid late, so default in month 40
    ("2014-06-01", "B", 6000, 16.0, 0, "2016-06-01"),
    ("2014-07-01", "A", 7000, 18.0, 1, "2014-09-01"),
    ("2014-07-01", "C", 8000, 20.0, 1, "2014-09-01"),
    ("2015-09-01", "C", 9000, 22.0, 0, "2018-09-01"),
]


def load(cfg, loans):
    with connect(cfg) as con:
        con.execute("""CREATE OR REPLACE TABLE int_population (
            loan_id BIGINT, issue_month DATE, grade VARCHAR, loan_amnt DOUBLE,
            int_rate_pct DOUBLE, default_flag INTEGER, last_pymnt_month DATE)""")
        rows = [(number, *loan) for number, loan in enumerate(loans)]
        con.executemany("INSERT INTO int_population VALUES (?, ?, ?, ?, ?, ?, ?)", rows)


def report(cfg, table):
    return pd.read_csv(cfg.path("reports") / "tables" / REPORTS[table])


@pytest.fixture
def small(tmp_path, monkeypatch):
    """Nine loans, small enough to check by hand. They cover two issue years, not three."""
    cfg = dataclasses.replace(load_config(sample=True), root=tmp_path)
    splits = {**cfg["splits"], "train": [dt.date(2012, 1, 1), dt.date(2013, 12, 1)]}
    cfg = dataclasses.replace(cfg, values={**cfg.values, "splits": splits})
    monkeypatch.setattr(module, "COLOURS", module.COLOURS[:2])
    load(cfg, LOANS)
    return cfg


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The synthetic loans, taken through both stages once."""
    cfg = dataclasses.replace(load_config(sample=True), root=tmp_path_factory.mktemp("vintage"))
    build_fixture(cfg, cfg.path("raw_file"))
    ingest(cfg)
    return cfg, vintage(cfg)


def test_curves_match_a_hand_worked_example(small):
    assert vintage(small) == {"loans": 6, "quarters": 2, "train_defaults": 2}
    curves = report(small, "rpt_vintage")
    first = curves[curves["issue_quarter"] == "2012-01-01"].set_index("months_on_book")
    assert first["cohort_loans"].eq(4).all()
    assert first["cumulative_default_rate"][[0, 3, 4, 5, 6, 40]].tolist() == [
        0, 0, 0.25, 0.25, 0.5, 0.5
    ]  # fmt: skip
    # April to June 2014: the late payer defaults after the 36-month term.
    second = curves[curves["issue_quarter"] == "2014-04-01"].set_index("months_on_book")
    assert second["cumulative_default_rate"][[36, 39, 40]].tolist() == [0, 0, 0.5]


def test_timing_uses_train_defaults_only(small):
    vintage(small)
    timing = report(small, "rpt_default_timing").set_index("months_on_book")
    assert timing["share_of_defaults"][lambda share: share > 0].to_dict() == {4: 0.5, 6: 0.5}
    assert timing["cumulative_share"].iloc[-1] == 1


def test_grade_table_has_groups_and_totals(small):
    vintage(small)
    table = report(small, "rpt_grade_quarter").set_index(["issue_quarter", "grade"])
    columns = ["loans", "loan_amount", "defaults", "default_rate", "average_interest_rate_pct"]
    assert table.loc[("All", "All"), columns].tolist() == [6, 21000, 3, 0.5, 11]
    assert table.loc[("All", "B"), columns].tolist() == [4, 18000, 1, 0.25, 13]
    assert table.loc[("2012-01-01", "All"), columns].tolist() == [4, 10000, 2, 0.5, 9]
    assert table.loc[("2012-01-01", "A"), columns].tolist() == [2, 3000, 2, 1, 7]
    assert len(table) == 3 + 2 + 2 + 1


def test_locked_loans_cannot_change_any_output(small):
    def output():
        folder = small.path("reports")
        return {file.name: file.read_bytes() for file in folder.rglob("*.*")}

    vintage(small)
    before = output()
    load(small, LOANS[:6])
    vintage(small)
    assert output() == before
    assert len(before) == len(REPORTS) + 2


def test_a_curve_that_misses_its_default_rate_stops_the_stage(small):
    # A negative delay puts the never-paid loan at month -1, off the start of the curve.
    values = {**small.values, "loss": {"months_from_last_payment_to_default": -1}}
    with pytest.raises(StopRule, match="2012-01-01"):
        vintage(dataclasses.replace(small, values=values))
    assert report(small, "rpt_vintage_check")["status"].tolist() == ["stop", "pass"]
    assert not (small.path("reports") / "figures").exists()


def test_synthetic_curves_meet_both_rules(built):
    cfg, counts = built
    curves = report(cfg, "rpt_vintage")
    assert counts["quarters"] == curves["issue_quarter"].nunique() == 10
    with connect(cfg) as con:
        actual = con.execute("""
            SELECT strftime(date_trunc('quarter', issue_month), '%Y-%m-%d'), avg(default_flag)
            FROM int_population WHERE issue_month < DATE '2014-07-01' GROUP BY 1""").fetchall()
    for quarter, rate in actual:
        line = curves.loc[curves["issue_quarter"] == quarter, "cumulative_default_rate"]
        assert line.is_monotonic_increasing
        assert line.iloc[-1] == pytest.approx(rate, abs=1e-12)


def test_charts_are_written(built):
    folder = built[0].path("reports") / "figures"
    for name in ("vintage_curves.png", "default_timing.png"):
        assert (folder / name).read_bytes().startswith(b"\x89PNG")


def test_axis_labels_do_not_repeat(built):
    cfg = built[0]
    charts = [
        module.vintage_chart(cfg, report(cfg, "rpt_vintage")),
        module.timing_chart(cfg, report(cfg, "rpt_default_timing")),
    ]
    for fig in charts:
        fig.canvas.draw()
        labels = [label.get_text() for label in fig.axes[0].get_yticklabels()]
        assert len(labels) == len(set(labels)) > 2


def test_only_synthetic_charts_are_labelled_synthetic(built):
    timing = report(built[0], "rpt_default_timing")
    for sample in (True, False):
        fig = module.timing_chart(dataclasses.replace(built[0], sample=sample), timing)
        assert fig.texts[0].get_text().startswith("SYNTHETIC") == sample
