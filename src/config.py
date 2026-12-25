"""Load and validate config/project.yaml."""

import copy
import datetime as dt
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_FILE = Path("config/project.yaml")

NUMBER = (int, float)
SCENARIO = {"odds_multiplier": NUMBER, "lgd_add": NUMBER, "weight": NUMBER}

# Every key the project uses, with its type. Missing and unknown keys both fail,
# so a typo in the YAML can't silently fall back to a default.
SCHEMA = {
    "seed": int,
    "paths": {"raw_file": str, "database": str, "processed": str, "models": str, "reports": str},
    "duckdb": {"memory_limit": str, "threads": int},
    "population": {
        "term_months": int,
        "issue_from": dt.date,
        "issue_to": dt.date,
        "max_unresolved_share": NUMBER,
        "min_months_after_maturity": int,
    },
    "quality": {
        "payment_tolerance": NUMBER,
        "min_payment_match": NUMBER,
        "max_annual_inc": NUMBER,
        "max_dti": NUMBER,
        "max_utilisation": NUMBER,
        "max_missing_change": NUMBER,
        "max_default_rate_change": NUMBER,
    },
    "splits": {"train": list, "tune": list, "oot": list},
    "features": {"numeric": list, "categorical": list},
    "scorecard": {
        "starting_groups": int,
        "max_bins": int,
        "min_bin_share": NUMBER,
        "min_iv": NUMBER,
        "investigate_iv": NUMBER,
        "max_correlation": NUMBER,
        "min_features": int,
        "max_features": int,
        "auc_tolerance": NUMBER,
        "l2_alpha": NUMBER,
        "base_score": NUMBER,
        "base_odds": NUMBER,
        "points_to_double_odds": NUMBER,
    },
    "xgboost": {
        "max_trials": int,
        "max_trees": int,
        "early_stopping": int,
        "grid": {
            "max_depth": list,
            "learning_rate": list,
            "min_child_weight": list,
            "subsample": list,
            "colsample_bytree": list,
        },
    },
    "validation": {
        "bootstrap_samples": int,
        "leakage_alarm_auc": NUMBER,
        "psi_watch": NUMBER,
        "psi_investigate": NUMBER,
        "income_bands": list,
        "target_shuffles": int,
        "income_shock": NUMBER,
        "score_bands": int,
    },
    "loss": {
        "months_from_last_payment_to_default": int,
        "min_defaults_per_lgd_segment": int,
        "size_bands": list,
        "min_lgd_gain": NUMBER,
        "scenarios": {"base": SCENARIO, "mild": SCENARIO, "severe": SCENARIO},
    },
    "cutoff": {
        "chosen_pd": (int, float, type(None)),
        "random_draws": int,
        "lowest_pd": NUMBER,
        "highest_pd": NUMBER,
        "step": NUMBER,
        "alternative_gap": NUMBER,
    },
    "export": {"min_cell_loans": int},
    "fixture": {"base_loans": int},
}


class ConfigError(ValueError):
    """The config file is missing, incomplete or inconsistent."""


@dataclass(frozen=True)
class Config:
    """Effective settings for one run, after any sample overrides."""

    values: dict
    root: Path
    sample: bool
    hash: str

    def __getitem__(self, key: str):
        return self.values[key]

    def path(self, name: str) -> Path:
        return self.root / self.values["paths"][name]

    @property
    def data_source(self) -> str:
        return "synthetic" if self.sample else "real"


def _check_keys(values: object, schema: dict, prefix: str = "") -> None:
    if not isinstance(values, dict):
        raise ConfigError(f"'{prefix.rstrip('.') or 'config'}' must be a group of settings")
    for key in schema:
        if key not in values:
            raise ConfigError(f"Missing config key: {prefix}{key}")
    for key, value in values.items():
        name = f"{prefix}{key}"
        if key not in schema:
            raise ConfigError(f"Unknown config key: {name}")
        expected = schema[key]
        if isinstance(expected, dict):
            _check_keys(value, expected, f"{name}.")
        elif isinstance(value, bool) or not isinstance(value, expected):
            raise ConfigError(f"Wrong type for config key: {name} (got {value!r})")


def _override(values: dict, changes: object, prefix: str = "") -> None:
    """Apply sample settings in place. A sample key must already exist in the main config."""
    if not isinstance(changes, dict):
        raise ConfigError(f"'sample.{prefix.rstrip('.')}' must be a group of settings")
    for key, value in changes.items():
        if key not in values:
            raise ConfigError(f"Unknown config key: sample.{prefix}{key}")
        if isinstance(values[key], dict):
            _override(values[key], value, f"{prefix}{key}.")
        else:
            values[key] = value


def _check_dates(values: dict) -> None:
    population = values["population"]
    previous_end = None
    for name in ("train", "tune", "oot"):
        months = values["splits"][name]
        if len(months) != 2 or not all(isinstance(month, dt.date) for month in months):
            raise ConfigError(f"splits.{name} must be a start date and an end date")
        start, end = months
        if start > end:
            raise ConfigError(f"splits.{name} ends before it starts")
        if previous_end is not None and start <= previous_end:
            raise ConfigError(f"splits.{name} overlaps the split before it or is out of order")
        if start < population["issue_from"] or end > population["issue_to"]:
            raise ConfigError(f"splits.{name} is outside the population dates")
        previous_end = end


def _check_paths_are_separate(root: Path, real: dict, sample: dict) -> None:
    """Stop a sample run from ever writing over real data, models or reports."""
    for sample_name, sample_path in sample.items():
        for real_name, real_path in real.items():
            a, b = (root / sample_path).resolve(), (root / real_path).resolve()
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise ConfigError(f"sample.paths.{sample_name} overlaps paths.{real_name}")


def load_config(root: Path = PROJECT_ROOT, sample: bool = False) -> Config:
    """Read the project config. With sample=True, apply the `sample` block on top."""
    file = Path(root) / CONFIG_FILE
    if not file.is_file():
        raise ConfigError(f"Config file not found: {file}")
    try:
        values = yaml.safe_load(file.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ConfigError(f"Config file is not valid YAML: {error}") from error
    if not isinstance(values, dict):
        raise ConfigError("Config file is empty or not a group of settings")

    overrides = values.pop("sample", None)
    if overrides is None:
        raise ConfigError("Missing config key: sample")
    merged = copy.deepcopy(values)
    _check_keys(values, SCHEMA)
    _override(merged, overrides)
    _check_keys(merged, SCHEMA)
    # A path left out of the sample block would send synthetic output to a real folder.
    for name in SCHEMA["paths"]:
        if name not in overrides.get("paths", {}):
            raise ConfigError(f"Missing config key: sample.paths.{name}")
    _check_paths_are_separate(Path(root), values["paths"], merged["paths"])

    effective = merged if sample else values
    _check_dates(effective)
    total_weight = sum(s["weight"] for s in effective["loss"]["scenarios"].values())
    if not math.isclose(total_weight, 1.0, abs_tol=1e-9):
        raise ConfigError(f"loss.scenarios weights add up to {total_weight}, not 1")

    # Hash before resolving paths, so the hash is the same on every machine.
    text = json.dumps(effective, sort_keys=True, default=str)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return Config(values=effective, root=Path(root), sample=sample, hash=digest)
