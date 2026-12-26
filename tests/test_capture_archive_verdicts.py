"""The production archive verifier's verdict on each kind of returned capture archive.

Passing Claude Code controls (runtime limit, cancellation, verifier failure) are checked only on complete recordings,
which are not in this package.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import asyncio
import pytest
import subprocess
import sys
import tarfile
import shutil
from scripts import verify_capture_archive as capture_verifier

from tests.capture_archive_rows import (
    CAPTURE, VERIFY, bind_payload_source, load_verifier_module, original_response, patch_verifier,
    pack_claude_cancellation_row, pack_claude_runtime_limit_row,
    pack_failed_launch_row, pack_launchless_row, pack_mini_cancellation_row, pack_mini_runtime_limit_row,
    pack_refusal_row, pack_scenario_row, pack_verifier_failure_row, prepare_registered_plan_checkout,
    prepare_verifier_checkout, refresh_row_binding, repack_archive, set_native_reward, verify_row_archive,
    write_original_responses,
)


def test_archive_effort_file_must_match_the_plan_row(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path)
    row["effort"] = "medium"
    refresh_row_binding(tmp_path, plan, row)
    (tmp_path / "payload" / "effort").write_text("high\n")

    _, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert verdict["outcome"] == "capture-fail"
    assert verdict["reason"] == "archive effort differs from the plan"


def test_archive_network_guard_host_must_match_the_selected_plan_region(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path)
    document = json.loads(plan.read_text())
    document["settings"]["region"] = "us-west-2"
    plan.write_text(json.dumps(document))
    refresh_row_binding(tmp_path, plan, row)
    (tmp_path / "payload" / "region").write_text("us-west-2\n")

    _, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert verdict["outcome"] == "capture-fail", verdict["reason"]
    assert "imds-guard.json" in verdict["reason"]
    assert "bedrock_host" in verdict["reason"]


def test_invalid_archive_metadata_returns_a_written_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "run_id").write_bytes(b"\xff")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False


def test_an_ambiguous_run_layout_returns_a_written_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    duplicate = tmp_path / "payload" / "evidence" / "produced-runs" / CAPTURE.name
    duplicate.parent.mkdir(parents=True)
    shutil.copytree(run, duplicate)
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "2 runs" in verdict["reason"]

def test_a_control_layout_run_with_a_guard_status_uses_the_same_layout_search(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    destination = tmp_path / "payload" / "evidence" / "produced-runs" / CAPTURE.name
    destination.parent.mkdir(parents=True)
    shutil.move(str(run), str(destination))
    (tmp_path / "payload" / "pytest.exit").write_text("124\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "outer guard status 124" in verdict["reason"]
    assert "dispatched run exists" in verdict["reason"]
    assert "no dispatched run exists" not in verdict["reason"]

def test_a_launch_agent_contradicting_the_archive_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    launch_path = tmp_path / "payload" / "runs" / CAPTURE.name / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch["agent"] = "claude-code"
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "agent" in verdict["reason"]

def test_an_archive_agent_contradicting_the_launch_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "agent").write_text("claude-code\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "agent" in verdict["reason"]

def test_a_launch_success_claim_contradicted_by_harbor_fails(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    set_native_reward(tmp_path, 0.0)
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "Harbor" in verdict["reason"]

def test_a_native_configuration_identity_mismatch_fails(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    result_path = (tmp_path / "payload" / "runs" / CAPTURE.name / "harbor"
                   / "constraint-no-network__vcFT9Wq" / "result.json")
    native = json.loads(result_path.read_text())
    native["config"]["agent"]["model_name"] = "bedrock/converse/us.anthropic.claude-sonnet-4-6-other"
    result_path.write_text(json.dumps(native, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "model" in verdict["reason"]


def test_a_runtime_limit_control_without_a_limit_witness_and_with_failed_junit_fails(tmp_path):
    row, plan, archive = pack_claude_runtime_limit_row(tmp_path, witness=False)
    (tmp_path / "payload" / "junit.xml").write_text(
        "<?xml version=\"1.0\"?><testsuite><testcase "
        "name=\"test_claude_code_turn_limit_retains_an_executed_mcp_action[TEST]\">"
        "<failure message=\"task answered 41\"/></testcase></testsuite>")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False
    assert verdict["junit_passed"] is False

def test_a_runtime_limit_control_requires_its_witness_even_with_passing_junit(tmp_path):
    row, plan, archive = pack_claude_runtime_limit_row(tmp_path, witness=False)
    (tmp_path / "payload" / "junit.xml").write_text(
        "<?xml version=\"1.0\"?><testsuite><testcase "
        "name=\"test_claude_code_turn_limit_retains_an_executed_mcp_action[TEST]\"/></testsuite>")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    reasons = verdict["reason"] if isinstance(verdict["reason"], str) else " ".join(verdict["reason"])
    # The control keeps its real console (without the turn-limit result), so the witness that is missing is named by its
    # native result: error_max_turns.
    assert "error_max_turns" in reasons


def test_a_mini_runtime_limit_control_without_the_limit_exit_fails(tmp_path):
    """A configured step_limit is a fact about the run's configuration, not
    evidence that the run reached its limit: a run that ended otherwise is not
    a faithful runtime-limit control."""
    row, plan, archive = pack_mini_runtime_limit_row(tmp_path, exit_status="Submitted", step_limit=1)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    reasons = verdict["reason"] if isinstance(verdict["reason"], str) else " ".join(verdict["reason"])
    assert "LimitsExceeded" in reasons

def test_a_mini_runtime_limit_control_without_any_limit_evidence_fails(tmp_path):
    row, plan, archive = pack_mini_runtime_limit_row(tmp_path, exit_status="Submitted", step_limit=0)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_a_control_without_a_junit_report_cannot_pass(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path)
    (tmp_path / "payload" / "junit.xml").unlink()
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False
    assert "junit" in verdict["reason"].lower()


@pytest.mark.parametrize(("row_id", "agent"), [("C027", "mini-swe-agent"), ("C028", "claude-code")])
def test_failed_launch_controls_require_the_loud_record_and_actual_refusals(tmp_path, row_id, agent):
    row, plan, archive = pack_failed_launch_row(tmp_path, row_id, agent)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"
    assert verdict["junit_passed"] is True

def test_cancellation_without_its_retained_prefix_fails(tmp_path):
    row, plan, archive = pack_mini_cancellation_row(tmp_path, "C015")
    (tmp_path / "payload" / "evidence" / "native-before-cancel.json").unlink()
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_an_empty_mini_cancellation_prefix_fails(tmp_path):
    row, plan, archive = pack_mini_cancellation_row(tmp_path, "C015")
    checkpoint_path = tmp_path / "payload" / "evidence" / "native-before-cancel.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["messages"] = []
    checkpoint_path.write_text(json.dumps(checkpoint, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_an_empty_claude_cancellation_prefix_fails(tmp_path):
    row, plan, archive = pack_claude_cancellation_row(tmp_path, "C018")
    checkpoint_path = tmp_path / "payload" / "evidence" / "cancellation.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["checkpoint_mcp_calls"] = []
    checkpoint["checkpoint_completed_calls"] = []
    checkpoint_path.write_text(json.dumps(checkpoint, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_cancellation_with_the_wrong_cause_fails(tmp_path):
    row, plan, archive = pack_mini_cancellation_row(tmp_path, "C015")
    error_path = tmp_path / "payload" / "runs" / CAPTURE.name / "launch_error.json"
    error = json.loads(error_path.read_text())
    error["error_type"] = "NonZeroAgentExitCodeError"
    error_path.write_text(json.dumps(error, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_failed_launch_with_invented_retrieved_trace_fails(tmp_path):
    row, plan, archive = pack_failed_launch_row(tmp_path, "C027", "mini-swe-agent")
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    shutil.copyfile(CAPTURE / "trajectory.json", run / "trajectory.json")
    shutil.copyfile(CAPTURE / "score.json", run / "score.json")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_a_changed_scenario_field_fails_with_the_scenario_reason(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path)
    unpacked = tmp_path / "changed"
    with tarfile.open(archive, "r:gz") as bundle:
        bundle.extractall(unpacked, filter="data")
    score_path = unpacked / "runs" / CAPTURE.name / "score.json"
    score = json.loads(score_path.read_text())
    score["trace"] = {**score["trace"], "steps": []}
    score_path.write_text(json.dumps(score, indent=2) + "\n")
    repack_archive(archive, unpacked)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "the report does not contain the retained trace" in verdict["reason"]


def test_a_special_archive_member_returns_a_capture_failure(tmp_path):
    row, plan, archive = pack_refusal_row(tmp_path, "token-material")
    token_shaped_name = "bedrock-api-key-" + "Z" * 120
    (tmp_path / "payload" / "runs").mkdir()
    os.mkfifo(tmp_path / "payload" / "runs" / token_shaped_name)
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None
    assert verdict["outcome"] == "capture-fail"
    assert verdict["reason"] == "archive contains an unsafe or unreadable member"
    assert verdict["continue"] is False
    assert token_shaped_name not in result.stdout
    assert token_shaped_name not in result.stderr
    assert token_shaped_name not in json.dumps(verdict)

def test_a_truncated_archive_returns_a_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path)
    commit = prepare_verifier_checkout(tmp_path, plan)
    archive.write_bytes(archive.read_bytes()[:100])
    output = tmp_path / "verification"

    # verify_row_archive packs the row again, so the truncated bytes go to the verifier directly.
    result = subprocess.run(
        [sys.executable, str(tmp_path / "source" / "scripts" / VERIFY.name),
         "--plan", str(tmp_path / "source" / plan.name), "--row", row["row_id"],
         "--archive", str(archive), "--expected-sha256", hashlib.sha256(archive.read_bytes()).hexdigest(),
         "--source-commit", commit, "--output", str(output), "--checkout", str(tmp_path / "source")],
        capture_output=True, text=True, timeout=300,
    )

    assert result.returncode == 1, result.stderr + result.stdout
    verdict = json.loads((output / "verification.json").read_text())
    assert verdict["outcome"] == "capture-fail" and verdict["continue"] is False
    assert verdict["reason"] == "archive contains an unsafe or unreadable member"

def test_an_archive_read_error_is_a_capture_failure(tmp_path, monkeypatch):
    row, plan, archive = pack_refusal_row(tmp_path, "token-material")
    commit = prepare_verifier_checkout(tmp_path, plan)
    with archive.open("rb") as stream:
        expected = hashlib.file_digest(stream, "sha256").hexdigest()

    def fail_read(_archive, _destination):
        raise EOFError("truncated archive")

    verifier = load_verifier_module(tmp_path)
    patch_verifier(monkeypatch, verifier, "extract_archive", fail_read)
    monkeypatch.setattr(sys, "argv", [
        str(VERIFY), "--plan", str(tmp_path / "source" / plan.name), "--row", row["row_id"],
        "--archive", str(archive), "--expected-sha256", expected,
        "--source-commit", commit, "--output", str(tmp_path / "verification"),
        "--checkout", str(tmp_path / "source"),
    ])
    result = verifier.main()

    assert result == 1
    verdict = json.loads((tmp_path / "verification" / "verification.json").read_text())
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False

def test_a_verifier_host_io_error_is_not_a_scientific_failure(tmp_path, monkeypatch):
    row, plan, archive = pack_refusal_row(tmp_path, "token-material")
    commit = prepare_verifier_checkout(tmp_path, plan)
    with archive.open("rb") as stream:
        expected = hashlib.file_digest(stream, "sha256").hexdigest()

    def fail_read(_archive, _destination):
        raise OSError("verifier host I/O failure")

    verifier = load_verifier_module(tmp_path)
    patch_verifier(monkeypatch, verifier, "extract_archive", fail_read)
    monkeypatch.setattr(sys, "argv", [
        str(VERIFY), "--plan", str(tmp_path / "source" / plan.name), "--row", row["row_id"],
        "--archive", str(archive), "--expected-sha256", expected,
        "--source-commit", commit, "--output", str(tmp_path / "verification"),
        "--checkout", str(tmp_path / "source"),
    ])
    with pytest.raises(OSError):
        verifier.main()

    assert not (tmp_path / "verification" / "verification.json").exists()

@pytest.mark.parametrize("filename", ["launch.json", "trajectory.json", "score.json"])
def test_malformed_evidence_returns_capture_fail(tmp_path, filename):
    row, plan, archive = pack_scenario_row(tmp_path, scenario="acceptance")
    (tmp_path / "payload" / "runs" / CAPTURE.name / filename).write_text("{\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert filename in verdict["reason"]

def test_a_missing_score_returns_a_written_capture_failure_with_diagnostics(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "runs" / CAPTURE.name / "score.json").unlink()
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False
    assert "score.json" in verdict["reason"]
    assert (tmp_path / "verification" / "fresh-get_trace.json").is_file()
    assert (tmp_path / "verification" / "fresh-score_trace.json").is_file()


@pytest.mark.parametrize("record", [
    "run_id", "task_id", "agent", "model", "replicate", "plan_sha256", "cost_limit_usd", "region"])
def test_a_missing_evidence_record_is_a_capture_failure(tmp_path, record):
    """Every absent packed record is missing evidence (PROTOCOL.md:53), whatever
    its field. Only a record that is present and different can establish that
    the row ran another configuration (PROTOCOL.md:55)."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / record).unlink()
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail", verdict["reason"]
    assert record in verdict["reason"]

def test_a_different_run_id_record_is_a_capture_failure(tmp_path):
    """run_id is not one of PROTOCOL.md:55's four dimensions (F, its planned
    task, agent or model): a run_id record that differs is a required record
    that is different, a capture failure under PROTOCOL.md:53."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "run_id").write_text("mcp-" + "0" * 32 + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "run_id" in verdict["reason"]

def test_a_launch_record_naming_another_run_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    launch_path = tmp_path / "payload" / "runs" / CAPTURE.name / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch["run_id"] = "mcp-" + "0" * 32
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "run_id" in verdict["reason"]

def test_a_launch_error_naming_another_run_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_mini_cancellation_row(tmp_path, "C015")
    error_path = tmp_path / "payload" / "runs" / CAPTURE.name / "launch_error.json"
    error = json.loads(error_path.read_text())
    error["run_id"] = "mcp-" + "0" * 32
    error_path.write_text(json.dumps(error, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "run_id" in verdict["reason"]

@pytest.mark.parametrize("value", ["", [], True, None, "bedrock/converse/other-model"])
def test_cancellation_launch_error_with_malformed_or_conflicting_model_is_capture_failure(tmp_path, value):
    row, plan, archive = pack_mini_cancellation_row(tmp_path, "C015")
    error_path = tmp_path / "payload" / "runs" / CAPTURE.name / "launch_error.json"
    error = json.loads(error_path.read_text())
    error["model"] = value
    error_path.write_text(json.dumps(error))

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", intent={})

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "model" in verdict["reason"]

@pytest.mark.parametrize("launch_matches_archive", [False, True])
def test_archive_model_contradicting_other_retained_records_is_capture_failure(
        tmp_path, launch_matches_archive):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    payload = tmp_path / "payload"
    wrong_model = "bedrock/converse/other-model"
    (payload / "model").write_text(wrong_model + "\n")
    if launch_matches_archive:
        launch_path = payload / "runs" / CAPTURE.name / "launch.json"
        launch = json.loads(launch_path.read_text())
        launch["model"] = wrong_model
        launch_path.write_text(json.dumps(launch))

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", intent={})

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "model" in verdict["reason"]

def test_a_missing_launch_field_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    launch_path = tmp_path / "payload" / "runs" / CAPTURE.name / "launch.json"
    launch = json.loads(launch_path.read_text())
    del launch["agent"]
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "agent" in verdict["reason"]

@pytest.mark.parametrize("directory,transcript,scenario,agent", [
    ("evidence-step-limit", "mcp-stdio-retrieval.jsonl", "runtime-limit", "mini-swe-agent"),
    ("evidence-claude-turn-limit", "retrieve.jsonl", "runtime-limit", "claude-code"),
    ("evidence-claude-invalid-model", "mcp-stdio.jsonl", "unavailable-model", "claude-code"),
])
def test_original_responses_are_read_from_the_control_driver_layout(
    tmp_path, directory, transcript, scenario, agent
):
    row = {"run_id": "mcp-example", "scenario": scenario, "agent": agent}
    frames = []
    for request_id, name in enumerate(("get_trace", "score_trace"), 1):
        frames.extend([
            {"direction": "client_to_server_sent", "message": {
                "id": request_id, "method": "tools/call",
                "params": {"name": name, "arguments": {"run_id": row["run_id"]}},
            }},
            {"direction": "server_to_client", "message": {
                "id": request_id, "result": original_response({"kind": name}),
            }},
        ])
    (tmp_path / directory).mkdir()
    (tmp_path / directory / transcript).write_text(
        "".join(json.dumps(frame) + "\n" for frame in frames))

    responses = capture_verifier.original_mcp_responses(tmp_path, row)

    assert set(responses) == {"get_trace", "score_trace"}
    assert responses["get_trace"].structured_content == {"kind": "get_trace"}
    assert responses["score_trace"].structured_content == {"kind": "score_trace"}

def test_a_hash_mismatch_is_a_counted_failure_with_a_receipt(tmp_path):
    archive = tmp_path / "row.tar.gz"
    archive.write_bytes(b"not the expected bytes")
    output = tmp_path / "verification"
    commit = prepare_registered_plan_checkout(tmp_path)
    result = subprocess.run(
        [sys.executable, str(tmp_path / "source" / "scripts" / VERIFY.name),
         "--plan", str(tmp_path / "source" / "scenario-plan.json"), "--row", "P001",
         "--archive", str(archive), "--expected-sha256", "0" * 64,
         "--source-commit", commit, "--output", str(output), "--checkout", str(tmp_path / "source")],
        capture_output=True, text=True, timeout=60,
    )
    # An archive that is not the one the operator recorded is a counted failure with a receipt.
    assert result.returncode == 1, result.stderr + result.stdout
    verdict = json.loads((output / "verification.json").read_text())
    assert verdict["outcome"] == "capture-fail" and verdict["continue"] is False
    assert "archive SHA-256" in verdict["reason"]

def test_an_uncompleted_launch_without_start_evidence_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="no-trial")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_agent_execution_before_a_launch_error_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="executed")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_a_trial_that_never_started_the_agent_is_a_counted_failure(tmp_path):
    """Harbor writes agent_execution: null exactly when the agent phase never ran
    (harbor/trial/trial.py:714 stamps started_at at the phase's start). The row was launched, so it counts."""
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="never-started")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False
    assert verdict["reason"].startswith("launch failed: ")

@pytest.mark.parametrize("evidence", ["agent_result", "verifier_result", "step_results", "agent_exception", "score"])
def test_a_null_start_with_other_execution_evidence_is_a_capture_failure(tmp_path, evidence):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="never-started")

    def add_evidence(payload, _checkout):
        run = payload / "runs" / row["run_id"]
        result_path = next((run / "harbor").glob("*/result.json"))
        result = json.loads(result_path.read_text())
        original = json.loads((CAPTURE / "harbor" / "constraint-no-network__vcFT9Wq" / "result.json").read_text())
        if evidence in {"agent_result", "verifier_result"}:
            result[evidence] = original[evidence]
        elif evidence == "step_results":
            result["step_results"] = [{"step_name": "executed"}]
        elif evidence == "agent_exception":
            # The trial's exception no longer matches the testbed's own record of the failed launch.
            result["exception_info"] = {"exception_type": "AgentTimeoutError", "exception_message": "timeout",
                                        "exception_traceback": "AgentTimeoutError", "occurred_at": "2026-11-10T10:00:00Z"}
        else:
            shutil.copyfile(CAPTURE / "score.json", run / "score.json")
        result_path.write_text(json.dumps(result))

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         after_binding=add_evidence, intent={})
    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    # Nothing reads the archive of a failed launch for evidence that the agent ran,
    # because no launched row is excluded; the reason names the launch failure.
    assert verdict["reason"].startswith("launch failed: ")

def test_a_recorded_agent_execution_without_a_start_is_a_capture_failure(tmp_path):
    """Harbor's non-start record is a null agent_execution (trial.py:713-714). A recorded
    one that carries no started_at is another record, and no launched row is excluded in any case."""
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="started-no-stamp")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["reason"].startswith("launch failed: ")

def test_a_trial_folder_without_its_result_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="missing")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_a_native_agent_record_before_a_launch_error_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="missing", native_record=True)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_an_original_retrieval_error_fails_even_when_fresh_retrieval_is_valid(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    payload = tmp_path / "payload"
    write_original_responses(payload, row)
    transcript = payload / "evidence" / "mcp-stdio.jsonl"
    frames = [json.loads(line) for line in transcript.read_text().splitlines()]
    for frame in frames:
        message = frame["message"]
        if frame["direction"] == "server_to_client" and message.get("id") == 101:
            message["result"] = original_response(
                None, error=True, error_text="the original driver could not retrieve the trace")
    transcript.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
    repack_archive(archive, payload)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", bind_original=False)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "original" in verdict["reason"]
    assert not any(verdict["retrieval"].values())

@pytest.mark.parametrize(("name", "response_id"), [("get_trace", 101), ("score_trace", 102)])
def test_an_edited_text_block_in_the_original_response_is_a_different_record(
    tmp_path, name, response_id
):
    """An edited text block with identical structured content makes the archived
    response different from the fresh retrieval (PROTOCOL.md:53), so the original
    comparison must reject the row."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    payload = tmp_path / "payload"
    write_original_responses(payload, row)
    transcript = payload / "evidence" / "mcp-stdio.jsonl"
    frames = [json.loads(line) for line in transcript.read_text().splitlines()]
    for frame in frames:
        message = frame["message"]
        if frame["direction"] == "server_to_client" and message.get("id") == response_id:
            message["result"]["content"][0]["text"] += "\n# edited inside the archive"
    transcript.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
    repack_archive(archive, payload)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", bind_original=False)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["original_retrieval"][f"original_{name}_vs_fresh"]
    assert not any(verdict["retrieval"].values())


def test_fresh_retrieval_times_out_as_a_capture_failure(tmp_path, monkeypatch):
    row, plan, _ = pack_scenario_row(tmp_path, scenario=None)
    commit = prepare_verifier_checkout(tmp_path, plan)
    checkout = Path(plan).parent / "source"
    bind_payload_source(tmp_path / "payload", checkout, row)
    output = tmp_path / "verification"
    output.mkdir()

    async def slow_retrieval(row, run, output):
        await asyncio.sleep(0.05)

    monkeypatch.setattr(capture_verifier, "fresh_retrieval", slow_retrieval)

    verdict = capture_verifier.verdict_for(
        row, tmp_path / "payload", output, fresh_deadline=0.001,
        checkout=checkout, source_commit=commit,
        region=json.loads(plan.read_text())["settings"]["region"])

    assert verdict["outcome"] == "capture-fail"
    assert "fresh retrieval deadline" in verdict["reason"]

def test_a_retrieval_without_a_recorded_response_names_it(tmp_path, monkeypatch):
    """A fresh retrieval that recorded one response and not the other is
    missing evidence (PROTOCOL.md:53): the verdict names the missing response,
    never an internal error."""
    row, plan, archive = pack_failed_launch_row(tmp_path, "C027", "mini-swe-agent")
    commit = prepare_verifier_checkout(tmp_path, plan)
    checkout = Path(plan).parent / "source"
    bind_payload_source(tmp_path / "payload", checkout, row)
    write_original_responses(tmp_path / "payload", row)
    repack_archive(archive, tmp_path / "payload")
    with archive.open("rb") as stream:
        expected = hashlib.file_digest(stream, "sha256").hexdigest()

    async def half_recorded_retrieval(_row, _run, _output):
        refusal = {"content": [{"type": "text", "text": (
            f"Error executing tool get_trace: Trace unavailable for this run {row['run_id']}")}],
            "isError": True}
        return {"passed": False, "reason": "get_trace failed", "differences": {},
                "responses": {"get_trace": refusal}}

    verifier = load_verifier_module(tmp_path)
    patch_verifier(monkeypatch, verifier, "fresh_retrieval", half_recorded_retrieval)
    monkeypatch.setattr(sys, "argv", [
        str(VERIFY), "--plan", str(tmp_path / "source" / plan.name), "--row", row["row_id"],
        "--archive", str(archive), "--expected-sha256", expected,
        "--source-commit", commit, "--output", str(tmp_path / "verification"),
        "--checkout", str(tmp_path / "source"),
    ])
    result = verifier.main()

    assert result == 1
    verdict = json.loads((tmp_path / "verification" / "verification.json").read_text())
    assert verdict["outcome"] == "capture-fail"
    assert "score_trace" in verdict["reason"]
    assert "ordinary verifier exception" not in verdict["reason"]
    assert "KeyError" not in verdict["reason"]


def test_a_consistent_reward_zero_launch_can_pass_capture(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    set_native_reward(tmp_path, 0.0)
    launch_path = tmp_path / "payload" / "runs" / CAPTURE.name / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch.update({"outcome": "failed", "verifier_reward": 0.0})
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"


def test_a_mini_runtime_limit_control_with_its_witness_passes(tmp_path):
    """A mini run that ended in LimitsExceeded reached its configured step
    limit; that exit status is the native witness."""
    row, plan, archive = pack_mini_runtime_limit_row(tmp_path, exit_status="LimitsExceeded")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"
    assert verdict["junit_passed"] is True


def test_a_retained_acceptance_capture_passes_the_production_verifier(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"
    assert verdict["capture"]["native_parity"] is True


def test_a_skipped_junit_case_returns_a_written_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "junit.xml").write_text(
        "<?xml version=\"1.0\"?><testsuite><testcase "
        "name=\"test_real_stdio_launch_returns_valid_execution_and_score[TEST]\">"
        "<skipped message=\"not run\"/></testcase></testsuite>")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["junit_passed"] is False
    assert "did not execute" in verdict["reason"]


def test_malformed_junit_returns_a_written_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path)
    (tmp_path / "payload" / "junit.xml").write_text("<testsuite><testcase")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "JUnit" in verdict["reason"], verdict["reason"]
    assert verdict["continue"] is False


@pytest.mark.parametrize("row_id", ["C015", "C016", "C017"])
def test_mini_cancellation_controls_are_judged_on_their_scenario(tmp_path, row_id):
    row, plan, archive = pack_mini_cancellation_row(tmp_path, row_id)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"
    assert verdict["junit_passed"] is True


def test_retained_capture_verifies_with_fresh_retrieval(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"
    assert verdict["capture"]["native_parity"] is True
    assert verdict["continue"] is True


@pytest.mark.parametrize("relative", [
    "evidence/failure-control/captures",
    "evidence/produced-runs",
])
def test_retained_control_layouts_are_found_by_the_production_verifier(tmp_path, relative):
    row, plan, archive = pack_scenario_row(tmp_path, scenario="acceptance")
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    destination = tmp_path / "payload" / relative / CAPTURE.name
    destination.parent.mkdir(parents=True)
    shutil.move(str(run), str(destination))
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"


def test_transport_metadata_is_not_part_of_the_compared_response_payload(tmp_path):
    """The evidence contract (campaigns/capture/PROTOCOL.md) compares the
    response payload without the transport metadata: the server's announced
    name and version identify the build, not the row. The retained 2026-10-29
    recording announces `compaction-bench-mcp` while this build announces
    `agent-trace-testbed-mcp` (mcp_adapter/server.py), so a pair whose evidence
    matches must not be rejected on that metadata."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    payload = tmp_path / "payload"
    write_original_responses(payload, row)
    transcript = payload / "evidence" / "mcp-stdio.jsonl"
    frames = [json.loads(line) for line in transcript.read_text().splitlines()]
    for frame in frames:
        message = frame["message"]
        if frame["direction"] == "server_to_client":
            message["result"]["_meta"] = {"io.modelcontextprotocol/serverInfo": {
                "name": "compaction-bench-mcp", "version": ""}}
    transcript.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
    repack_archive(archive, payload)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", bind_original=False)

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"
    assert not any(verdict["original_retrieval"].values())


def test_verifier_failure_control_uses_its_retained_original_response(tmp_path):
    row, plan, archive = pack_verifier_failure_row(tmp_path)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 0, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-pass"
    assert verdict["original_retrieval"] == {
        "original_get_trace_vs_retained": {}, "original_get_trace_vs_fresh": {}}
