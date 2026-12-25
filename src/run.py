"""Run pipeline stages: python -m src.run --stage <name> [--sample]"""

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

from src.config import PROJECT_ROOT, Config, ConfigError, load_config
from src.cutoff import cutoff
from src.db import StopRule
from src.export import export
from src.features import features
from src.fixture import build_fixture
from src.ingest import ingest
from src.loss import ecl
from src.train import train
from src.validate import validate
from src.vintage import vintage

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NOT_BUILT = 3  # argparse already uses 2 for a bad command

# Stages in run order, with the milestone that builds each one.
MILESTONES = {
    "ingest": "M1",
    "vintage": "M2",
    "features": "M3",
    "train": "M4",
    "validate": "M5",
    "ecl": "M6",
    "cutoff": "M7",
    "export": "M8",
}
# A milestone adds its stage here as name: function. The function takes the
# config and returns row counts for the manifest.
BUILT = {
    "ingest": ingest,
    "vintage": vintage,
    "features": features,
    "train": train,
    "validate": validate,
    "ecl": ecl,
    "cutoff": cutoff,
    "export": export,
}


def _git_commit(root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _write_manifest(cfg: Config, stage: str, status: str, row_counts: dict) -> None:
    file = cfg.path("reports") / "run_manifest.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "time": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "git_commit": _git_commit(cfg.root),
        "config_hash": cfg.hash,
        "data_source": cfg.data_source,
        "stage": stage,
        "status": status,
        "row_counts": row_counts,
    }
    file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def run(stage: str, sample: bool = False, root: Path = PROJECT_ROOT) -> int:
    """Run one stage, or all of them in order. Return the exit code."""
    try:
        cfg = load_config(root, sample)
    except ConfigError as error:
        print(f"Config error: {error}", file=sys.stderr)
        return EXIT_FAILED

    row_counts = {}
    raw_file = cfg.path("raw_file")
    if sample:
        try:
            row_counts["fixture"] = build_fixture(cfg, raw_file)
        except Exception:
            _write_manifest(cfg, stage, "failed", row_counts)
            raise
        print(f"Built {row_counts['fixture']['rows_in']:,} synthetic rows: {raw_file}")
    elif not raw_file.is_file():
        print(
            f"Raw file not found: {raw_file}\n"
            "Download it as README.md describes, or add --sample to use synthetic loans.",
            file=sys.stderr,
        )
        _write_manifest(cfg, stage, "failed", row_counts)
        return EXIT_FAILED

    for name in MILESTONES if stage == "all" else [stage]:
        if name not in BUILT:
            message = f"Stage '{name}' is not built yet. {MILESTONES[name]} builds it."
            print(message, file=sys.stderr)
            _write_manifest(cfg, name, "not_built", row_counts)
            return EXIT_NOT_BUILT
        try:
            row_counts[name] = BUILT[name](cfg)
        except StopRule as reason:
            print(f"Stage '{name}' stopped: {reason}", file=sys.stderr)
            _write_manifest(cfg, name, "failed", row_counts)
            return EXIT_FAILED
        except Exception:
            _write_manifest(cfg, name, "failed", row_counts)
            raise
        print(f"Finished stage '{name}'.")
    _write_manifest(cfg, stage, "ok", row_counts)
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.run", description=__doc__)
    parser.add_argument("--stage", required=True, choices=[*MILESTONES, "all"])
    parser.add_argument("--sample", action="store_true", help="use synthetic loans, not real data")
    args = parser.parse_args(argv)
    return run(args.stage, args.sample)


if __name__ == "__main__":
    sys.exit(main())
