"""An archive is judged against the registered plan and the registered source: the plan's
digest and settings, the producer commit and its retained bytes, and the verifier's own checkout."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

from tests.capture_archive_rows import (
    CAPTURE, PROJECT, VERIFY, _verifier_project_files, pack_scenario_row, prepare_registered_plan_checkout,
    prepare_verifier_checkout, repack_archive, verify_row_archive,
)


def test_the_archive_plan_hash_must_match_the_plan_being_judged(tmp_path):
    """A plan record that differs is a required record that is different
    (PROTOCOL.md:53), not one of PROTOCOL.md:55's four dimensions."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    document = json.loads(plan.read_text())
    document["family"]["alpha"] = 0.5
    plan.write_text(json.dumps(document, indent=2) + "\n")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "plan_sha256" in verdict["reason"]

def test_the_plan_requires_a_fresh_retrieval_deadline(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    document = json.loads(plan.read_text())
    del document["settings"]["fresh_retrieval_deadline_seconds"]
    plan.write_text(json.dumps(document, indent=2) + "\n")
    (tmp_path / "payload" / "plan_sha256").write_text(
        hashlib.sha256(plan.read_bytes()).hexdigest() + "\n")
    repack_archive(archive, tmp_path / "payload")

    result, _ = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode != 0, result.stderr + result.stdout
    assert "plan settings lack fresh_retrieval_deadline_seconds" in result.stderr
    assert "KeyError" not in result.stderr


def test_the_unbound_retained_capture_side_channel_is_rejected(tmp_path):
    output = tmp_path / "verification"
    archive = tmp_path / "retained.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(CAPTURE, arcname=".")
    commit = prepare_registered_plan_checkout(tmp_path)
    result = subprocess.run(
        [sys.executable, str(tmp_path / "source" / "scripts" / VERIFY.name),
         "--plan", str(tmp_path / "source" / "scenario-plan.json"), "--row", "P001",
         "--archive", str(archive), "--expected-sha256", hashlib.sha256(archive.read_bytes()).hexdigest(),
         "--source-commit", commit, "--output", str(output), "--checkout", str(tmp_path / "source"),
         "--retained-capture", str(CAPTURE)],
        capture_output=True, text=True, timeout=300,
    )

    assert result.returncode != 0, result.stderr + result.stdout
    assert "unrecognized arguments: --retained-capture" in result.stderr

def test_a_missing_archive_source_commit_is_a_capture_failure(tmp_path):
    """A missing required record is missing evidence (PROTOCOL.md:53): the
    possibly executed row stays a capture failure inside n = c + x."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None, record_source=False)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification", bind_source=False)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "source_commit" in verdict["reason"]

def test_a_retained_producer_commit_other_than_f_is_rejected(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    def change_producer_commit(payload, checkout):
        run = payload / "runs" / row["run_id"]
        identity_path = run / "source_identity.json"
        identity = json.loads(identity_path.read_text())
        identity["repository"]["commit"] = "0" * 40
        identity_path.write_text(json.dumps(identity, indent=2) + "\n")

    result, verdict = verify_row_archive(
        plan, row, archive, tmp_path / "verification", after_binding=change_producer_commit)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    reasons = verdict["reason"] if isinstance(verdict["reason"], str) else " ".join(verdict["reason"])
    assert "producer" in reasons or "source_identity" in reasons

def test_altered_retained_implementation_bytes_are_rejected(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    def change_implementation(payload, checkout):
        run = payload / "runs" / row["run_id"]
        (run / "source" / "implementation" / "mcp_adapter" / "runtime.py").write_text(
            (run / "source" / "implementation" / "mcp_adapter" / "runtime.py").read_text()
            + "\n# retained bytes changed after the source identity was recorded\n")

    result, verdict = verify_row_archive(
        plan, row, archive, tmp_path / "verification", after_binding=change_implementation)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    reasons = verdict["reason"] if isinstance(verdict["reason"], str) else " ".join(verdict["reason"])
    assert "runtime.py" in reasons

def test_model_only_control_rejects_a_replaced_task_verifier(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    row["transformation"] = "nonexistent model id"
    document = json.loads(plan.read_text())
    document["rows"] = [row]
    plan.write_text(json.dumps(document))
    (tmp_path / "payload" / "plan_sha256").write_text(hashlib.sha256(plan.read_bytes()).hexdigest())

    def replace_verifier(payload, checkout):
        run = payload / "runs" / row["run_id"]
        name = f"task/{row['task_id']}/tests/test.sh"
        path = run / "source" / name
        path.write_text(path.read_text() + "\n# substituted verifier\n")
        identity_path = run / "source_identity.json"
        identity = json.loads(identity_path.read_text())
        identity["sha256"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        identity_path.write_text(json.dumps(identity))

    result, verdict = verify_row_archive(
        plan, row, archive, tmp_path / "verification", after_binding=replace_verifier)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "task" in json.dumps(verdict["reason"]).lower()

def test_unrecorded_task_file_is_not_accepted(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)

    def add_unrecorded_file(payload, checkout):
        task = payload / "runs" / row["run_id"] / "source" / "task" / row["task_id"]
        (task / "unexpected.txt").write_text("extra task input\n")

    result, verdict = verify_row_archive(
        plan, row, archive, tmp_path / "verification", after_binding=add_unrecorded_file)

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"

def test_uncommitted_verifier_changes_are_rejected(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    commit = prepare_verifier_checkout(tmp_path, plan, dirty=True)
    repack_archive(archive, tmp_path / "payload")

    result = subprocess.run(
        [sys.executable, str(tmp_path / "source" / "scripts" / VERIFY.name),
         "--plan", str(tmp_path / "source" / plan.name), "--row", row["row_id"],
         "--archive", str(archive), "--expected-sha256", hashlib.sha256(archive.read_bytes()).hexdigest(),
         "--source-commit", commit, "--output", str(tmp_path / "verification"),
         "--checkout", str(tmp_path / "source")],
        capture_output=True, text=True, timeout=60,
    )

    assert result.returncode != 0, result.stderr + result.stdout
    assert "uncommitted changes" in result.stderr
    assert not (tmp_path / "verification" / "verification.json").exists()

def test_archive_cost_and_region_must_match_the_plan(tmp_path):
    """cost_limit_usd and region are not among PROTOCOL.md:55's four (F, its
    planned task, agent or model): a settings record that differs is a required
    record that is different (PROTOCOL.md:53)."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    (tmp_path / "payload" / "cost_limit_usd").write_text("3.5\n")
    (tmp_path / "payload" / "region").write_text("eu-west-2\n")
    repack_archive(archive, tmp_path / "payload")

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict["outcome"] == "capture-fail"
    assert "cost_limit_usd" in verdict["reason"] or "region" in verdict["reason"]

def test_verifier_checkout_excludes_untracked_source(tmp_path):
    _, plan, _ = pack_scenario_row(tmp_path)
    untracked = PROJECT / "untracked_verifier_probe.py"
    untracked.write_text("# test probe\n")
    try:
        prepare_verifier_checkout(tmp_path, plan)
        assert not (tmp_path / "source" / untracked.name).exists()
        required = _verifier_project_files()
        assert Path("mcp_adapter/run_evidence.py") in required
        assert Path("scripts/package_live_controls.py") in required
        missing = {str(path) for path in required if not (tmp_path / "source" / path).is_file()}
        assert not missing, missing
    finally:
        untracked.unlink()
