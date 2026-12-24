import json
from pathlib import Path
import shutil

from harbor.models.trial.paths import TrialPaths
from harbor.models.trial.result import TrialResult, VerifierResult
import pytest

from mcp_adapter.runtime import Runtime
from mcp_adapter.run_evidence import _retain_trace
from mcp_adapter.trace_report import score_trace
EXPECTED_FIELDS = {"trace_id", "trace", "task_verifier", "missing_evidence"}
RUN_DIR = (Path(__file__).resolve().parents[1] / "evidence/trace-testbed-2026-10-29"
           / "captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70")


@pytest.mark.parametrize("verifier", [
    {"rewards": {"reward": 1.0}, "metadata": {"checked": True}},
    {"rewards": None},
    {},
], ids=["a-full-result", "a-result-without-rewards", "an-empty-result"])
def test_report_serializes_the_harbor_trace_and_verifier_as_four_fields(verifier):
    """README.md, Trace reports: only a missing verifier result (None) is reported as missing."""
    trajectory = json.loads((RUN_DIR / "trajectory.json").read_text())

    report = score_trace(trajectory, trace_id="mcp-one", task_verifier=verifier)
    dumped = report.model_dump(mode="json")

    assert set(dumped) == EXPECTED_FIELDS
    assert dumped["trace_id"] == "mcp-one"
    assert dumped["trace"] == trajectory
    assert dumped["task_verifier"] == verifier
    assert dumped["missing_evidence"] == {}


def test_report_marks_a_missing_verifier_without_inventing_one():
    trajectory = json.loads((RUN_DIR / "trajectory.json").read_text())

    dumped = score_trace(
        trajectory, trace_id="mcp-missing", task_verifier=None
    ).model_dump(mode="json")

    assert set(dumped) == EXPECTED_FIELDS
    assert dumped["task_verifier"] is None
    assert dumped["missing_evidence"] == {
        "task_verifier": "No task verifier result was supplied."
    }


def test_runtime_report_reads_the_full_verifier_from_a_retained_run():
    runs = (
        Path(__file__).resolve().parents[1]
        / "evidence"
        / "trace-testbed-2026-10-29"
        / "captures-mcp-cohort"
    )
    runtime = Runtime(tasks={}, runs_root=runs, cost_limit=1.0)

    report = runtime.score_trace("mcp-f507e2b1ffa0407695d16a478eef2c70")

    assert set(report) == EXPECTED_FIELDS
    assert report["trace_id"] == "mcp-f507e2b1ffa0407695d16a478eef2c70"
    assert report["task_verifier"] == {"rewards": {"reward": 1.0}}
    assert report["missing_evidence"] == {}


def retained_trial(run_dir, reward, trial_name="mcp-workspace-sum__trial"):
    """A trial folder as Harbor leaves it: the capture's trace beside its own result.json."""
    trial_dir = run_dir / "harbor" / trial_name
    (trial_dir / "agent").mkdir(parents=True)
    shutil.copyfile(RUN_DIR / "trajectory.json", trial_dir / "agent" / "trajectory.json")
    (native_result,) = RUN_DIR.glob("harbor/*/result.json")
    trial = TrialResult.model_validate_json(native_result.read_text())
    trial.verifier_result = VerifierResult(rewards={"reward": reward})
    (trial_dir / "result.json").write_text(trial.model_dump_json(indent=4))
    return trial_dir


def test_a_retained_trace_scores_with_the_verifier_result_harbor_wrote_and_no_second_copy(tmp_path):
    run_id = "mcp-f507e2b1ffa0407695d16a478eef2c70"
    run_dir = tmp_path / "runs" / run_id
    trial_dir = retained_trial(run_dir, 1.0)
    shutil.copyfile(RUN_DIR / "launch.json", run_dir / "launch.json")

    _retain_trace(TrialPaths(trial_dir), run_dir, secrets=())

    saved = json.loads((run_dir / "score.json").read_text())
    assert set(saved) == EXPECTED_FIELDS
    assert saved["task_verifier"] == {"rewards": {"reward": 1.0}}
    assert saved["missing_evidence"] == {}
    assert not (run_dir / "task-verifier.json").exists()
    assert Runtime(tasks={}, runs_root=run_dir.parent, cost_limit=1).score_trace(run_id) == saved


def test_the_report_takes_its_verifier_result_from_harbors_trial_result_alone(tmp_path):
    """Another file in the run folder cannot overrule the result Harbor wrote."""
    run_id = "mcp-f507e2b1ffa0407695d16a478eef2c70"
    run_dir = tmp_path / run_id
    retained_trial(run_dir, 1.0)
    for name in ("trajectory.json", "launch.json"):
        shutil.copyfile(RUN_DIR / name, run_dir / name)
    (run_dir / "task-verifier.json").write_text(json.dumps({"rewards": {"reward": 12345}}))

    report = Runtime(tasks={}, runs_root=tmp_path, cost_limit=1.0).score_trace(run_id)

    assert report["task_verifier"] == {"rewards": {"reward": 1.0}}


def test_a_trial_result_that_is_a_link_is_not_followed(tmp_path):
    """The task container writes beside the trial folder's records: a link is never read through."""
    run_id = "mcp-f507e2b1ffa0407695d16a478eef2c70"
    run_dir = tmp_path / run_id
    trial_dir = retained_trial(run_dir, 1.0)
    for name in ("trajectory.json", "launch.json"):
        shutil.copyfile(RUN_DIR / name, run_dir / name)
    elsewhere = tmp_path / "elsewhere.json"
    (trial_dir / "result.json").rename(elsewhere)
    (trial_dir / "result.json").symlink_to(elsewhere)

    report = Runtime(tasks={}, runs_root=tmp_path, cost_limit=1.0).score_trace(run_id)

    assert report["task_verifier"] is None
    assert report["missing_evidence"] == {"task_verifier": "No task verifier result was supplied."}


@pytest.mark.parametrize(("rewards", "task_verifier", "missing_evidence"), [
    ([], None, {"task_verifier": "No task verifier result was supplied."}),
    ([1.0], {"rewards": {"reward": 1.0}}, {}),
    ([1.0, 0.0], None, {"task_verifier": "No task verifier result was supplied."}),
], ids=["no-trial-result", "one-trial-result", "two-trial-results"])
def test_a_run_reports_the_verifier_result_of_its_one_trial(
    tmp_path, rewards, task_verifier, missing_evidence
):
    """A run has one trial, and its verifier result is the one in that trial's result.json.
    With no trial result, or with two that may differ, no result is chosen, and the
    report says the verifier result is missing."""
    run_id = "mcp-f507e2b1ffa0407695d16a478eef2c70"
    run_dir = tmp_path / run_id
    run_dir.mkdir()
    for name in ("trajectory.json", "launch.json"):
        shutil.copyfile(RUN_DIR / name, run_dir / name)
    native_result = next((RUN_DIR / "harbor").glob("*/result.json"))
    for index, reward in enumerate(rewards):
        trial = TrialResult.model_validate_json(native_result.read_text())
        trial.verifier_result = VerifierResult(rewards={"reward": reward})
        (run_dir / "harbor" / f"mcp-workspace-sum__trial{index}").mkdir(parents=True)
        (run_dir / "harbor" / f"mcp-workspace-sum__trial{index}" / "result.json").write_text(
            trial.model_dump_json())

    report = Runtime(tasks={}, runs_root=tmp_path, cost_limit=1.0).score_trace(run_id)

    assert report["task_verifier"] == task_verifier
    assert report["missing_evidence"] == missing_evidence


@pytest.mark.parametrize("valid", [True, False])
def test_reward_validity_is_independent_of_the_value_and_the_saved_score(tmp_path, valid):
    """The same zero has two meanings. Replay reads the trial and launch, never the saved score."""
    from mcp_adapter.run_evidence import read_task_verifier
    from harbor.models.trial.result import ExceptionInfo

    run = tmp_path / RUN_DIR.name
    trial_dir = retained_trial(run, 0.0)
    path = trial_dir / "result.json"
    trial = TrialResult.model_validate_json(path.read_bytes())
    trial.exception_info = None if valid else ExceptionInfo(
        exception_type="NonZeroAgentExitCodeError", exception_message="constructed",
        exception_traceback="", occurred_at=trial.finished_at)
    path.write_text(trial.model_dump_json())
    assert trial.reward_valid is valid
    launch = {"run_id": run.name, "reward_valid": valid, "verifier_reward": 0.0,
              "score_format": "task-verifier-validity-v1"}
    (run / "launch.json").write_text(json.dumps(launch))

    _retain_trace(TrialPaths(trial_dir), run, secrets=(), reward_valid=trial.reward_valid)
    saved = json.loads((run / "score.json").read_bytes())
    assert set(saved) == EXPECTED_FIELDS
    assert saved["task_verifier"]["reward_valid"] is valid
    assert saved["task_verifier"]["rewards"] == {"reward": 0.0}
    assert saved["missing_evidence"] == {}
    (run / "score.json").write_text("{}")
    runtime = Runtime(tasks={}, runs_root=tmp_path, cost_limit=1)
    assert runtime.score_trace(run.name) == saved

    # Earlier launches recorded validity in launch.json only. Keep exact
    # historical replay while letting an analyst ask for the adjacent flag.
    del launch["score_format"]
    (run / "launch.json").write_text(json.dumps(launch))
    assert runtime.score_trace(run.name)["task_verifier"] == {"rewards": {"reward": 0.0}}
    assert read_task_verifier(run, include_reward_valid=True) == saved["task_verifier"]
    del launch["reward_valid"]
    (run / "launch.json").write_text(json.dumps(launch))
    assert read_task_verifier(run, include_reward_valid=True) == {"rewards": {"reward": 0.0}}


@pytest.mark.parametrize("change", [
    {"reward_valid": False}, {"reward_valid": 1}, {"reward_valid": "true"}, {"reward_valid": None},
    {"run_id": "another-run"}, {"score_format": "unsupported"}, {"verifier_reward": 1.0},
])
def test_a_disagreeing_or_malformed_launch_cannot_supply_score_validity(tmp_path, change):
    from mcp_adapter.run_evidence import read_task_verifier

    run = tmp_path / RUN_DIR.name
    retained_trial(run, 0.0)
    launch = {"run_id": run.name, "reward_valid": True, "verifier_reward": 0.0,
              "score_format": "task-verifier-validity-v1", **change}
    (run / "launch.json").write_text(json.dumps(launch))
    with pytest.raises(ValueError):
        read_task_verifier(run)


def test_missing_verifier_stays_missing_and_a_launch_link_cannot_supply_validity(tmp_path):
    from mcp_adapter.run_evidence import read_task_verifier

    run = tmp_path / RUN_DIR.name
    run.mkdir()
    launch = {"run_id": run.name, "reward_valid": True, "verifier_reward": 0.0,
              "score_format": "task-verifier-validity-v1"}
    (run / "launch.json").write_text(json.dumps(launch))
    assert read_task_verifier(run) is None
    retained_trial(run, 0.0)
    (run / "launch.json").rename(tmp_path / "other.json")
    (run / "launch.json").symlink_to(tmp_path / "other.json")
    with pytest.raises(OSError):
        read_task_verifier(run)


def test_december_replays_unchanged_and_the_six_zeros_keep_their_distinct_flags():
    """Rebuild the original report first, then read validity separately without modifying it."""
    from mcp_adapter.run_evidence import read_task_verifier

    runs = RUN_DIR.parents[1] / "capture-campaign-2026-12-04"
    runtime = Runtime(tasks={}, runs_root=runs, cost_limit=1)
    zeros = {}
    reports = sorted(runs.glob("mcp-*/score.json"))
    assert len(reports) == 146
    for path in reports:
        original = json.loads(path.read_bytes())
        rebuilt = runtime.score_trace(path.parent.name)
        assert json.dumps(rebuilt, sort_keys=True) == json.dumps(original, sort_keys=True)
        verifier = read_task_verifier(path.parent, include_reward_valid=True)
        if verifier is not None and verifier["rewards"]["reward"] == 0:
            row = json.loads((path.parent / "verification.json").read_bytes())["row_id"]
            zeros[row] = verifier["reward_valid"]
            assert "reward_valid" not in original["task_verifier"]
    assert zeros == {"C006": True, "C007": True, "C023": True,
                     "C024": False, "C025": False, "C026": False}
