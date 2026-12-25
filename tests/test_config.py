import datetime as dt

import pytest
import yaml

from src.config import CONFIG_FILE, ConfigError, load_config


def edit(project, change):
    file = project / CONFIG_FILE
    values = yaml.safe_load(file.read_text(encoding="utf-8"))
    change(values)
    file.write_text(yaml.safe_dump(values), encoding="utf-8")


def test_project_config_loads():
    cfg = load_config()
    assert cfg["population"]["term_months"] == 36
    assert cfg["cutoff"]["chosen_pd"] == 0.22
    assert cfg.data_source == "real"


def month(year, number):
    return dt.date(year, number, 1)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda v: v.pop("seed"), "Missing config key: seed"),
        (lambda v: v["scorecard"].pop("min_iv"), "Missing config key: scorecard.min_iv"),
        (lambda v: v.pop("sample"), "Missing config key: sample"),
        (lambda v: v["sample"]["paths"].pop("models"), "Missing config key: sample.paths.models"),
        (lambda v: v["scorecard"].update(min_ivv=1), "Unknown config key: scorecard.min_ivv"),
        (lambda v: v["sample"]["loss"].update(x=1), "Unknown config key: sample.loss.x"),
        (lambda v: v.update(seed="42"), "Wrong type for config key: seed"),
        (lambda v: v.update(duckdb=None), "'duckdb' must be a group"),
        (lambda v: v["sample"].update(paths=None), "'sample.paths' must be a group"),
        (lambda v: v["splits"].update(tune=[month(2013, 12), month(2014, 6)]), "overlaps"),
        (lambda v: v["splits"].update(tune=[month(2014, 6), month(2014, 1)]), "ends before"),
        (lambda v: v["splits"].update(oot=[month(2014, 7), month(2015, 10)]), "outside"),
        (lambda v: v["splits"].update(oot=[month(2014, 7)]), "a start date and an end date"),
        (
            lambda v: v["sample"]["paths"].update(raw_file=v["paths"]["raw_file"]),
            "sample.paths.raw_file overlaps paths.raw_file",
        ),
        (lambda v: v["sample"]["paths"].update(models="reports/x"), "overlaps paths.reports"),
        (lambda v: v["sample"]["paths"].update(reports="data"), "sample.paths.reports overlaps"),
        (lambda v: v["loss"]["scenarios"]["mild"].update(weight=0.4), "not 1"),
    ],
)
def test_bad_config_fails_with_a_clear_message(project, change, message):
    edit(project, change)
    with pytest.raises(ConfigError, match=message):
        load_config(project)


@pytest.mark.parametrize(("text", "message"), [("seed: [1", "not valid YAML"), ("", "is empty")])
def test_unreadable_config_fails(project, text, message):
    (project / CONFIG_FILE).write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(project)


def test_missing_config_file_fails(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path)


def test_sample_overrides_apply_only_in_sample_mode():
    real, sample = load_config(), load_config(sample=True)
    assert real["loss"]["min_defaults_per_lgd_segment"] == 500
    assert real["cutoff"]["chosen_pd"] == 0.22
    assert sample["loss"]["min_defaults_per_lgd_segment"] == 30
    assert sample["cutoff"]["chosen_pd"] == 0.15
    assert sample["splits"] == real["splits"]
    assert sample.data_source == "synthetic"


def test_sample_paths_are_separate_from_real_paths():
    real, sample = load_config(), load_config(sample=True)
    real_paths = [real.path(name).resolve() for name in real["paths"]]
    for name in sample["paths"]:
        path = sample.path(name).resolve()
        for other in real_paths:
            assert not path.is_relative_to(other)
            assert not other.is_relative_to(path)


def test_hash_follows_the_effective_settings(project):
    before = load_config(project)
    assert before.hash == load_config().hash  # does not depend on the folder
    assert before.hash != load_config(project, sample=True).hash
    edit(project, lambda v: v.update(seed=43))
    assert load_config(project).hash != before.hash
