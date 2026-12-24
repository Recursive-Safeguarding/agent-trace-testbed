"""How the verifier reads the records the operator writes around a dispatch: the dispatch
intent, the driver status, the outer guard status, and nonlaunch and refusal records."""

from __future__ import annotations

import json
import pytest
import subprocess
import shutil

from tests.capture_archive_rows import (
    CAPTURE, affirm_wrong_model, bind_payload_source, pack_driver_status_row, pack_launchless_row,
    pack_mini_cancellation_row, pack_refusal_row, pack_scenario_row, repack_archive, verify_row_archive,
)


@pytest.mark.parametrize("omit", [(), ("session",)])
def test_dispatch_intent_overrides_nonlaunch_with_missing_evidence(tmp_path, omit):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    shutil.rmtree(tmp_path / "payload" / "runs")
    (tmp_path / "payload" / "pytest.exit").unlink()
    (tmp_path / "payload" / "nonlaunch.json").write_text(json.dumps({
        "row_id": row["row_id"], "reason": "not dispatched",
        "recorded_at": "2026-11-10T10:01:00Z",
    }))

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         intent={}, omit_intent_fields=omit)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False

@pytest.mark.parametrize("status", [None, "not-an-integer", "2"])
def test_dispatch_intent_counts_wrong_configuration_beside_missing_status(tmp_path, status):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    affirm_wrong_model(tmp_path / "payload")
    status_path = tmp_path / "payload" / "pytest.exit"
    if status is None:
        status_path.unlink()
    else:
        status_path.write_text(status + "\n")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", intent={})

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert row["model"] in verdict["reason"]
    assert "bedrock/converse/other-model" in verdict["reason"]
    assert "archive/model" in verdict["reason"]

@pytest.mark.parametrize("missing", ["junit.xml", "source_identity.json"])
def test_dispatch_intent_counts_wrong_configuration_beside_other_missing_evidence(tmp_path, missing):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    affirm_wrong_model(tmp_path / "payload")

    def omit_record(payload, _checkout):
        path = payload / missing if missing == "junit.xml" else payload / "runs" / row["run_id"] / missing
        path.unlink()

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         intent={}, after_binding=omit_record)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert row["model"] in verdict["reason"] and "bedrock/converse/other-model" in verdict["reason"]
    assert "archive/model" in verdict["reason"]

@pytest.mark.parametrize("field,value", [("agent", ""), ("source_commit", "not-a-git-commit")])
def test_dispatch_intent_does_not_count_an_unparseable_configuration_as_wrong(tmp_path, field, value):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    def invalidate_record(payload, _checkout):
        (payload / field).write_text(value + "\n")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         intent={}, after_binding=invalidate_record)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert field in verdict["reason"]

def test_dispatch_intent_does_not_trust_a_symlinked_configuration_record(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    def link_agent_to_model(payload, _checkout):
        (payload / "agent").unlink()
        (payload / "agent").symlink_to("model")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         intent={}, after_binding=link_agent_to_model)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "agent" in verdict["reason"]

def test_dispatch_intent_counts_wrong_configuration_beside_a_symlinked_status(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    affirm_wrong_model(tmp_path / "payload")

    def link_status_to_replicate(payload, _checkout):
        (payload / "pytest.exit").unlink()
        (payload / "pytest.exit").symlink_to("replicate")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         intent={}, after_binding=link_status_to_replicate)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "archive/model" in verdict["reason"]

def test_verifier_requires_a_regular_intent_file(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         intent={}, intent_link=True)

    assert result.returncode != 0, result.stderr + result.stdout
    assert verdict is None
    assert "intent must be a regular file" in result.stderr

def test_a_symlinked_nonlaunch_is_not_affirmative_evidence(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    payload = tmp_path / "payload"
    shutil.rmtree(payload / "runs")
    (payload / "pytest.exit").unlink()
    (payload / "junit.xml").unlink()
    (payload / "affirmative-nonlaunch.json").write_text(json.dumps({
        "row_id": row["row_id"], "reason": "not dispatched", "recorded_at": "2026-11-10T10:01:00Z",
    }))
    (payload / "nonlaunch.json").symlink_to("affirmative-nonlaunch.json")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_a_symlinked_driver_status_is_not_execution_evidence(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    def link_status_to_replicate(payload, _checkout):
        (payload / "pytest.exit").unlink()
        (payload / "pytest.exit").symlink_to("replicate")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         after_binding=link_status_to_replicate)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

@pytest.mark.parametrize(("changes", "field"), [
    ({"schema": "wrong"}, "schema"),
    ({"row_id": "OTHER", "session": "capture-OTHER"}, "row_id"),
    ({"registered_commit": "0" * 40}, "registered_commit"),
    ({"created_at": "not-a-timestamp"}, "created_at"),
    ({"created_at": "2026-11-10T10:00:00+01:00"}, "created_at"),
    ({"session": "capture-OTHER"}, "session"),
    ({"unexpected": True}, "unexpected"),
])
def test_verifier_refuses_an_invalid_dispatch_intent(tmp_path, changes, field):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         intent=changes)

    assert result.returncode != 0, result.stdout + result.stderr
    assert verdict is None
    assert "unrecognized arguments" not in result.stderr
    assert field in result.stderr


@pytest.mark.parametrize("refusal_kind", ["token-material", "unsafe-output"])
def test_a_refusal_archive_is_a_capture_failure(tmp_path, refusal_kind):
    row, plan, archive = pack_refusal_row(tmp_path, refusal_kind)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert refusal_kind in verdict["reason"]
    assert verdict["continue"] is False

def test_a_refusal_beside_a_wrong_agent_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_refusal_row(tmp_path, "token-material")
    (tmp_path / "payload" / "agent").write_text("claude-code\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "archive/agent" in verdict["reason"]

@pytest.mark.parametrize("refusal_form", ["invalid-utf8", "directory"])
def test_an_unreadable_refusal_record_is_a_capture_failure(tmp_path, refusal_form):
    row, plan, archive = pack_refusal_row(tmp_path, "token-material")
    refusal = tmp_path / "payload" / "refused"
    if refusal_form == "directory":
        refusal.unlink()
        refusal.mkdir()
    else:
        refusal.write_bytes(b"\xff\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False
    assert "invalid kind" in verdict["reason"]

def test_a_malformed_driver_status_does_not_hide_a_refusal(tmp_path):
    row, plan, archive = pack_refusal_row(tmp_path, "token-material")
    (tmp_path / "payload" / "pytest.exit").write_text("not-an-integer\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None
    assert verdict["outcome"] == "capture-fail"
    assert "token-material" in verdict["reason"]

@pytest.mark.parametrize("status", [2, 3, 4, 5])
def test_a_driver_error_without_a_run_is_a_capture_failure(tmp_path, status):
    row, plan, archive = pack_driver_status_row(tmp_path, status)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

@pytest.mark.parametrize("status", [2, 3, 4, 5])
def test_a_driver_error_with_a_dispatched_run_is_a_capture_failure(tmp_path, status):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "pytest.exit").write_text(f"{status}\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert f"driver exited with status {status}" in verdict["reason"]

def test_a_missing_driver_status_with_a_run_is_a_capture_failure(tmp_path):
    """A dispatched run with no pytest.exit is not "never ran": the absent
    status record is missing evidence (PROTOCOL.md:53, :60)."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "pytest.exit").unlink()
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "pytest.exit" in verdict["reason"]

def test_a_missing_driver_status_without_a_run_is_a_capture_failure(tmp_path):
    """Missing records do not establish that the planned row did not execute."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    shutil.rmtree(tmp_path / "payload" / "runs")
    (tmp_path / "payload" / "pytest.exit").unlink()
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "pytest.exit" in verdict["reason"]

@pytest.mark.parametrize("status", [124, 137])
def test_an_outer_guard_status_without_a_run_is_a_capture_failure(tmp_path, status):
    row, plan, archive = pack_driver_status_row(tmp_path, status)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert f"outer guard status {status}" in verdict["reason"]
    assert "no run directory was retained" in verdict["reason"]

def test_an_outer_guard_status_with_an_ambiguous_run_layout_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    duplicate = tmp_path / "payload" / "evidence" / "produced-runs" / CAPTURE.name
    duplicate.parent.mkdir(parents=True)
    shutil.copytree(run, duplicate)
    (tmp_path / "payload" / "pytest.exit").write_text("124\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "outer guard status 124" in verdict["reason"]
    assert "a dispatched run exists but its identity does not match the registered run" in verdict["reason"]
    assert "2 runs" in verdict["reason"]

def test_a_nonnumeric_driver_status_returns_a_written_capture_failure(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "pytest.exit").write_text("killed\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False

@pytest.mark.parametrize("name", ["launch.json", "launch_error.json"])
def test_a_null_configuration_record_is_not_a_nonlaunch(tmp_path, name):
    row, plan, archive = pack_launchless_row(tmp_path, trial_result="never-started")
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    (run / name).write_text("null\n")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", intent={})

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert name in verdict["reason"]

def test_a_missing_run_without_affirmative_nonlaunch_evidence_is_a_capture_failure(tmp_path):
    row, plan, archive = pack_driver_status_row(tmp_path, 1)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False

def test_an_archive_that_holds_a_nonlaunch_record_is_a_counted_failure(tmp_path):
    """A row that has an archive is capture-pass or capture-fail. A nonlaunch.json in the
    archive is not a not-started verdict (not-started comes only from the external nonlaunch record)."""
    row, plan, archive = pack_driver_status_row(tmp_path, 1)
    (tmp_path / "payload" / "pytest.exit").unlink()
    (tmp_path / "payload" / "junit.xml").unlink()
    (tmp_path / "payload" / "nonlaunch.json").write_text(json.dumps({
        "row_id": row["row_id"],
        "reason": "the producer refused dispatch before the agent started",
        "recorded_at": "2026-11-08T00:00:00Z",
    }) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False

@pytest.mark.parametrize("evidence", ["started_at", "evidence/mcp-stdio.jsonl"])
def test_dispatch_record_overrides_an_affirmative_nonlaunch(tmp_path, evidence):
    row, plan, archive = pack_driver_status_row(tmp_path, 1)
    (tmp_path / "payload" / "pytest.exit").unlink()
    (tmp_path / "payload" / "junit.xml").unlink()
    (tmp_path / "payload" / "nonlaunch.json").write_text(json.dumps({
        "row_id": row["row_id"], "reason": "not dispatched",
        "recorded_at": "2026-11-08T00:00:00Z",
    }))
    record = tmp_path / "payload" / evidence
    record.parent.mkdir(exist_ok=True)
    if evidence.endswith(".jsonl"):
        record.write_text(json.dumps({"direction": "client_to_server_sent", "message": {
            "method": "tools/call", "params": {"name": "launch_task",
                "arguments": {"run_id": row["run_id"]}},
        }}) + "\n")
    else:
        record.write_text("2026-11-08T00:00:01Z\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stdout + result.stderr
    assert verdict["outcome"] == "capture-fail"

def test_an_archive_of_a_control_that_holds_a_nonlaunch_record_is_a_counted_failure(tmp_path):
    row, plan, archive = pack_driver_status_row(tmp_path, 1)
    (tmp_path / "payload" / "pytest.exit").unlink()
    (tmp_path / "payload" / "nonlaunch.json").write_text(json.dumps({
        "row_id": row["row_id"],
        "reason": "the producer refused dispatch before the agent started",
        "recorded_at": "2026-11-08T00:00:00Z",
    }) + "\n")
    (tmp_path / "payload" / "junit.xml").unlink()
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False

def test_an_archive_of_a_scenario_row_that_holds_a_nonlaunch_record_is_a_counted_failure(tmp_path):
    """A scenario row with an archive is capture-pass or capture-fail too."""
    row, plan, archive = pack_mini_cancellation_row(tmp_path, "C015")
    shutil.rmtree(tmp_path / "payload" / "runs")
    shutil.rmtree(tmp_path / "payload" / "evidence")
    (tmp_path / "payload" / "pytest.exit").unlink()
    (tmp_path / "payload" / "junit.xml").unlink()
    (tmp_path / "payload" / "nonlaunch.json").write_text(json.dumps({
        "row_id": row["row_id"],
        "reason": "the producer refused dispatch before the agent started",
        "recorded_at": "2026-11-08T00:00:00Z",
    }) + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert verdict["continue"] is False

def test_deleting_started_at_from_an_archive_with_a_nonlaunch_record_does_not_make_it_not_started(tmp_path):
    """With no intent supplied, an archive that keeps finished_at and holds a nonlaunch.json but no
    started_at is capture-fail; classifying it as not-started would turn 1 failure in 60 into 0 in 59."""
    row, plan, archive = pack_driver_status_row(tmp_path, 1)
    payload = tmp_path / "payload"
    (payload / "junit.xml").unlink(missing_ok=True)
    (payload / "pytest.exit").unlink()
    (payload / "started_at").unlink(missing_ok=True)
    (payload / "finished_at").write_text("2026-11-08T00:00:02Z\n")
    (payload / "nonlaunch.json").write_text(json.dumps({
        "row_id": row["row_id"], "reason": "the producer refused dispatch", "recorded_at": "2026-11-08T00:00:00Z"}) + "\n")
    repack_archive(archive, payload)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail" and verdict["continue"] is False

@pytest.mark.parametrize("dimension", ["model", "agent", "task_id", "source_commit"])
@pytest.mark.parametrize("missing", ["junit.xml", "pytest.exit", "trial_uri"])
def test_wrong_configuration_is_a_capture_failure_whatever_else_is_missing(tmp_path, dimension, missing):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    def change_evidence(payload, checkout):
        run = payload / "runs" / row["run_id"]
        launch_path = run / "launch.json"
        result_path = next((run / "harbor").glob("*/result.json"))
        launch = json.loads(launch_path.read_text())
        result = json.loads(result_path.read_text())
        if dimension == "source_commit":
            other = tmp_path / "other-source"
            shutil.copytree(checkout, other)
            with (other / "README.md").open("a") as stream:
                stream.write("\nA different source revision.\n")
            subprocess.run(["git", "-C", str(other), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(other), "-c", "user.name=Test", "-c",
                            "user.email=test@example.com", "commit", "-q", "-m", "other source"], check=True)
            bind_payload_source(payload, other, row)
        else:
            value = {"model": "bedrock/converse/other-model", "agent": "claude-code",
                     "task_id": "other-task"}[dimension]
            (payload / dimension).write_text(value + "\n")
            launch[dimension] = value
            launch_path.write_text(json.dumps(launch))
            if dimension == "model":
                result["config"]["agent"]["model_name"] = value
            elif dimension == "agent":
                result["config"]["agent"]["import_path"] = "mcp_adapter.locked_agent:LockedClaudeCode"
            else:
                result["task_name"] = value
        if missing == "trial_uri":
            del result["trial_uri"]
        else:
            (payload / missing).unlink()
        result_path.write_text(json.dumps(result))

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         after_binding=change_evidence, intent={})
    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert f"archive/{dimension}" in verdict["reason"]
