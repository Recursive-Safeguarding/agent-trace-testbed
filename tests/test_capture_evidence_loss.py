"""Lost execution and binding evidence must not become an exclusion."""

import json
import shutil
import subprocess
import sys

from harbor.models.trial.error_policy import policy_for
import pytest

from tests.capture_archive_rows import (
    CAPTURE, REPORT, affirm_wrong_model, bind_payload_source, pack_launchless_row,
    pack_scenario_row, verify_row_archive, write_original_responses,
)


def assert_reported_failure(tmp_path, plan, verdict):
    registration = tmp_path / "registration.json"
    registration.write_text(json.dumps({"commit": verdict["source_commit"],
                                        "plan_sha256": verdict["plan_sha256"]}))
    output = tmp_path / "campaign-report.json"
    process = subprocess.run([
        sys.executable, str(REPORT), "--plan", str(plan),
        "--verification", str(tmp_path / "verification" / "verification.json"),
        "--registration", str(registration), "--output", str(output),
    ], capture_output=True, text=True, timeout=120)
    assert process.returncode == 0, process.stderr + process.stdout
    row = json.loads(output.read_text())["rows"][0]
    assert row["outcome"] == "capture-fail"
    assert row["reason"] == verdict["reason"]


@pytest.mark.parametrize("evidence", [
    "reward", "reward-json", "command-output", "agent-log", "driver-responses", "passing-junit",
])
def test_nonstart_with_retained_execution_evidence_is_a_failure(tmp_path, evidence):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="never-started")

    def change(payload, _checkout):
        run = payload / "runs" / row["run_id"]
        trial = next(path for path in (run / "harbor").iterdir() if path.is_dir())
        if evidence == "passing-junit":
            (payload / "junit.xml").write_text(
                '<?xml version="1.0"?><testsuite><testcase '
                f'name="{row["driver"]["node"]}[{row["row_id"]}]"/></testsuite>')
        if evidence in {"reward", "reward-json"}:
            path = trial / "verifier" / ("reward.txt" if evidence == "reward" else "reward.json")
            path.parent.mkdir(exist_ok=True)
            path.write_text("1")
        elif evidence in {"command-output", "agent-log"}:
            path = trial / "agent" / ("command-0/stdout.txt" if evidence == "command-output" else "claude-code.txt")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("agent ran\n")
        elif evidence == "driver-responses":
            for name in ("trajectory.json", "score.json"):
                shutil.copyfile(CAPTURE / name, run / name)
            write_original_responses(payload, row)
            for name in ("trajectory.json", "score.json"):
                (run / name).unlink()

    process, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                          bind_original=False, after_binding=change, intent={})
    assert verdict is not None, process.stderr
    assert_reported_failure(tmp_path, plan, verdict)
    assert (process.returncode, verdict["outcome"]) == (1, "capture-fail")


@pytest.mark.parametrize("error", [
    "EnvironmentStartTimeoutError", "NonZeroAgentExitCodeError", "ApiError", "ApiRateLimitError",
    "VerifierTimeoutError", "RewardFileNotFoundError", "AddTestsDirError", "DownloadVerifierDirError",
])
def test_a_launch_failure_of_any_class_is_a_counted_failure(tmp_path, error):
    """With the phase fields null and the launch record agreeing, a launch failure of each of these eight
    recorded classes is a counted failure (capture-fail), not an exclusion."""
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="never-started")

    def change(payload, _checkout):
        run = payload / "runs" / row["run_id"]
        path = next((run / "harbor").glob("*/result.json"))
        result = json.loads(path.read_text())
        result["exception_info"] = {"exception_type": error, "exception_message": "error",
                                    "exception_traceback": "error", "occurred_at": "2026-11-10T10:00:00Z"}
        path.write_text(json.dumps(result))
        record = json.loads((run / "launch_error.json").read_text())
        record["sub_exceptions"] = [{"type": error, "message": "error"}]
        record["failure_cause"] = policy_for(error).cause.value
        (run / "launch_error.json").write_text(json.dumps(record))

    process, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                          bind_original=False, after_binding=change, intent={})
    assert verdict is not None, process.stderr
    assert (process.returncode, verdict["outcome"]) == (1, "capture-fail")
    assert verdict["reason"].startswith("launch failed: ")


@pytest.mark.parametrize("field", ["plan_sha256", "run_id", "replicate"])
@pytest.mark.parametrize("missing", ["deleted", "blank"])
def test_missing_binding_cannot_exclude_a_row(tmp_path, field, missing):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    affirm_wrong_model(tmp_path / "payload")
    path = tmp_path / "payload" / field
    if missing == "deleted":
        path.unlink()
    else:
        path.write_text("\n")
    process, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                          bind_original=False, intent={})
    assert verdict is not None, process.stderr
    assert_reported_failure(tmp_path, plan, verdict)
    assert (process.returncode, verdict["outcome"]) == (1, "capture-fail")
    assert field in verdict["reason"]


@pytest.mark.parametrize("removed", ["launch", "harbor"])
def test_completed_launch_missing_a_configuration_record_cannot_exclude(tmp_path, removed):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    affirm_wrong_model(tmp_path / "payload")
    run = tmp_path / "payload" / "runs" / row["run_id"]
    path = run / "launch.json" if removed == "launch" else next((run / "harbor").glob("*/result.json"))
    path.unlink()
    process, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                          bind_original=False, intent={})
    assert verdict is not None, process.stderr
    assert_reported_failure(tmp_path, plan, verdict)
    assert (process.returncode, verdict["outcome"]) == (1, "capture-fail")


@pytest.mark.parametrize("case", ["identity", "harbor", "deep-json"])
def test_evidence_errors_produce_one_line_archive_relative_reasons(tmp_path, case):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    if case != "identity":
        affirm_wrong_model(tmp_path / "payload")

    def change(payload, checkout):
        run = payload / "runs" / row["run_id"]
        identity = run / "source_identity.json"
        if case == "identity":
            other = tmp_path / "other-source"
            shutil.copytree(checkout, other)
            with (other / "README.md").open("a") as stream:
                stream.write("\nA different source revision.\n")
            subprocess.run(["git", "-C", str(other), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(other), "-c", "user.name=Test", "-c",
                            "user.email=test@example.com", "commit", "-q", "-m", "other"], check=True)
            bind_payload_source(payload, other, row)
            identity.write_text('{"repository":{"commit":"  "}}')
        elif case == "deep-json":
            identity.write_text("[" * 200000)
        else:
            path = next((run / "harbor").glob("*/result.json"))
            result = json.loads(path.read_text())
            result["config"]["agent"]["override_timeout_sec"] = "xx"
            path.write_text(json.dumps(result))

    process, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                          bind_original=False, after_binding=change, intent={})
    assert verdict is not None, process.stderr
    assert_reported_failure(tmp_path, plan, verdict)
    assert (process.returncode, verdict["outcome"]) == (1, "capture-fail")
    assert "\n" not in verdict["reason"]
    assert str(tmp_path) not in verdict["reason"]
    assert "archive/" in verdict["reason"]


def test_recorded_execution_without_start_has_no_other_execution_evidence(tmp_path):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="started-no-stamp")

    def change(payload, _checkout):
        path = next((payload / "runs" / row["run_id"] / "harbor").glob("*/result.json"))
        result = json.loads(path.read_text())
        result.update(agent_result=None, verifier_result=None, step_results=[])
        path.write_text(json.dumps(result))

    process, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                          bind_original=False, after_binding=change, intent={})
    assert verdict is not None, process.stderr
    assert (process.returncode, verdict["outcome"]) == (1, "capture-fail")
    assert verdict["reason"].startswith("launch failed: ")
