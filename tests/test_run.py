import json
import subprocess

import pytest

from src import run as runner
from src.config import load_config


def manifest(project, folder="reports"):
    return json.loads((project / folder / "run_manifest.json").read_text(encoding="utf-8"))


@pytest.fixture
def raw_file(project):
    path = load_config(project).path("raw_file")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    return path


@pytest.fixture
def nothing_built(monkeypatch):
    monkeypatch.setattr(runner, "BUILT", {})


@pytest.mark.parametrize(("stage", "milestone"), runner.MILESTONES.items())
@pytest.mark.usefixtures("nothing_built")
def test_unbuilt_stage_names_its_milestone(project, raw_file, capsys, stage, milestone):
    assert runner.run(stage, root=project) == runner.EXIT_NOT_BUILT
    assert f"'{stage}' is not built yet. {milestone} builds it." in capsys.readouterr().err
    assert manifest(project)["status"] == "not_built"


def test_unknown_stage_is_rejected(capsys):
    with pytest.raises(SystemExit) as error:
        runner.main(["--stage", "deploy"])
    assert error.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_missing_raw_file_is_reported_first(project, capsys):
    assert runner.run("all", root=project) == runner.EXIT_FAILED
    message = capsys.readouterr().err
    assert "Raw file not found" in message
    assert "not built" not in message
    assert manifest(project)["status"] == "failed"


def test_bad_config_is_reported(tmp_path, capsys):
    assert runner.run("all", root=tmp_path) == runner.EXIT_FAILED
    assert "Config error" in capsys.readouterr().err


def test_sample_run_writes_only_under_sample(project, monkeypatch):
    monkeypatch.setattr(runner, "BUILT", {})
    assert runner.run("all", sample=True, root=project) == runner.EXIT_NOT_BUILT
    assert {path.name for path in project.iterdir()} == {"config", "sample"}

    result = manifest(project, "sample/reports")
    assert set(result) == {
        "time", "git_commit", "config_hash", "data_source", "stage", "status", "row_counts"
    }  # fmt: skip
    assert (result["stage"], result["status"]) == ("ingest", "not_built")
    assert result["data_source"] == "synthetic"
    assert result["config_hash"] == load_config(project, sample=True).hash
    assert result["git_commit"] is None  # the temporary folder is not a repository
    assert result["row_counts"]["fixture"]["rows_in"] > 5000


def test_built_stages_run_in_order(project, raw_file, monkeypatch):
    calls = []
    stages = {name: lambda cfg, name=name: calls.append(name) or 1 for name in runner.MILESTONES}
    monkeypatch.setattr(runner, "BUILT", stages)
    assert runner.run("all", root=project) == runner.EXIT_OK
    assert calls == list(runner.MILESTONES)
    result = manifest(project)
    assert (result["stage"], result["status"], result["data_source"]) == ("all", "ok", "real")


def test_crashed_stage_is_recorded_and_raised(project, raw_file, monkeypatch):
    def crash(cfg):
        raise RuntimeError("boom")

    monkeypatch.setattr(runner, "BUILT", {"ingest": crash})
    with pytest.raises(RuntimeError, match="boom"):
        runner.run("ingest", root=project)
    assert (manifest(project)["stage"], manifest(project)["status"]) == ("ingest", "failed")


@pytest.mark.usefixtures("nothing_built")
def test_failed_fixture_build_replaces_the_old_manifest(project, monkeypatch):
    runner.run("ingest", sample=True, root=project)

    def crash(cfg, path):
        raise OSError("disk full")

    monkeypatch.setattr(runner, "build_fixture", crash)
    with pytest.raises(OSError, match="disk full"):
        runner.run("all", sample=True, root=project)
    result = manifest(project, "sample/reports")
    assert (result["stage"], result["status"], result["row_counts"]) == ("all", "failed", {})


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--stage", "all", "--sample"], ("all", True)),
        (["--stage", "ecl"], ("ecl", False)),
    ],
)
def test_command_line_reaches_the_runner(monkeypatch, argv, expected):
    monkeypatch.setattr(runner, "run", lambda stage, sample: (stage, sample))
    assert runner.main(argv) == expected


@pytest.mark.usefixtures("nothing_built")
def test_manifest_records_the_git_commit(project, raw_file, monkeypatch):
    done = subprocess.CompletedProcess([], 0, stdout="abc123\n")
    monkeypatch.setattr(runner.subprocess, "run", lambda *args, **kwargs: done)
    runner.run("ingest", root=project)
    assert manifest(project)["git_commit"] == "abc123"


@pytest.mark.usefixtures("nothing_built")
def test_missing_git_is_not_an_error(project, raw_file, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(runner.subprocess, "run", no_git)
    runner.run("ingest", root=project)
    assert manifest(project)["git_commit"] is None


def test_stop_rule_is_reported_without_a_crash(project, raw_file, capsys, monkeypatch):
    def stop(cfg):
        raise runner.StopRule("unresolved loans are too high")

    monkeypatch.setattr(runner, "BUILT", {"ingest": stop})
    assert runner.run("all", root=project) == runner.EXIT_FAILED
    assert "Stage 'ingest' stopped: unresolved loans are too high" in capsys.readouterr().err
    assert (manifest(project)["stage"], manifest(project)["status"]) == ("ingest", "failed")
