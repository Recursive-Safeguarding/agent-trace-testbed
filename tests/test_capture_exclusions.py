"""No launched row is excluded: lost, damaged or contradictory evidence is a counted failure.

Every case drives the production verifier and report CLIs. The non-start archives
are bytes that Harbor 0.25.0 and the testbed's launch path wrote on an RS AWS
builder (tests/data/nonstart, recorded from real runs with a
task image that cannot be pulled, an agent installation that fails inside the
started container, and an unreachable Docker daemon). The other 59 planned rows
are synthetic passes, so each assertion is the bound that one row moves.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from tests.capture_archive_rows import (
    CAPTURE, PLAN, PLAN_SHA256, REPORT, bind_payload_source, empty_trial_folders, install_real_nonstart,
    pack_scenario_row, rekey_embedded_ids, verify_row_archive,
)

DATA = Path(__file__).resolve().parent / "data" / "nonstart"
OTHER_MODEL = "bedrock/converse/other-model"
COUNTED = ("capture-fail", 1, 60, 0.07663999)


def edit_json(path, change):
    document = json.loads(path.read_text())
    change(document)
    path.write_text(json.dumps(document, indent=2) + "\n")


def trial_of(run):
    (trial,) = [path for path in (run / "harbor").iterdir() if path.is_dir()]
    return trial


def observe(tmp_path, row_id="P001", *, fixture=None, change=None, bind_original=False, empty_folders=False,
            capture=CAPTURE):
    """Verify one archive of a registered row, then report it beside synthetic passes of all other rows.

    Each synthetic pass has a tool-call count, which the archive verifier writes for every ordinary pass."""
    _, plan, archive = pack_scenario_row(tmp_path, scenario=None, capture=capture)
    plan.write_bytes(PLAN.read_bytes())
    rows = json.loads(plan.read_text())["rows"]
    row = next(item for item in rows if item["row_id"] == row_id)
    payload = tmp_path / "payload"
    old_run = payload / "runs" / capture.name
    if fixture is None:
        run = old_run.rename(old_run.with_name(row["run_id"]))
        launch = json.loads((run / "launch.json").read_text())
        (run / "launch.json").write_text(json.dumps({**launch, "run_id": row["run_id"]}))
        rekey_embedded_ids(run, capture.name, row["run_id"])
    else:
        assert (DATA / fixture / "run-id.txt").read_text().strip() == row["run_id"]
        install_real_nonstart(payload, row, fixture)
        if empty_folders:
            empty_trial_folders(payload / "runs" / row["run_id"], fixture)
    for name in ("run_id", "task_id", "model", "agent", "replicate"):
        (payload / name).write_text(str(row[name]) + "\n")
    (payload / "plan_sha256").write_text(PLAN_SHA256 + "\n")

    def after_binding(payload, checkout):
        if change is not None:
            change(payload, payload / "runs" / row["run_id"], checkout, row)

    process, verdict = verify_row_archive(
        plan, row, archive, tmp_path / "verification", bind_original=bind_original,
        after_binding=after_binding, intent={})
    assert verdict is not None, process.stderr
    verdicts = [tmp_path / "verification" / "verification.json"]
    for other in rows:
        if other["row_id"] == row["row_id"]:
            continue
        path = tmp_path / (other["row_id"] + ".json")
        path.write_text(json.dumps({
            "row_id": other["row_id"], "outcome": "capture-pass", "reason": None,
            "source_commit": verdict["source_commit"], "plan_sha256": PLAN_SHA256,
            "capture": {"native_call_count": 3}}))
        verdicts.append(path)
    registration = tmp_path / "REGISTRATION.json"
    registration.write_text(json.dumps({"commit": verdict["source_commit"], "plan_sha256": PLAN_SHA256}))
    report_path = tmp_path / "campaign-report.json"
    reported = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(plan),
         *sum((["--verification", str(path)] for path in verdicts), []),
         "--registration", str(registration), "--output", str(report_path)],
        capture_output=True, text=True, timeout=120)
    assert reported.returncode == 0, reported.stderr + reported.stdout
    report = json.loads(report_path.read_text())
    assert report["complete"] is True
    reason = verdict["reason"]
    return {
        "verdict": verdict, "process": process,
        "reason": "" if reason is None else reason if isinstance(reason, str) else " ".join(reason),
        "result": (verdict["outcome"], report["ordinary"].get("capture-fail", 0),
                   report["ordinary"]["assessable_originals"], report["ordinary"]["upper_failure_limit"]),
    }


def expect(observed, outcome):
    name, failures, assessable, bound = outcome
    actual = observed["result"]
    assert actual[:3] == (name, failures, assessable), observed["reason"]
    assert actual[3] == pytest.approx(bound, abs=1e-8)
    assert "\n" not in observed["reason"]


# --- The real launch failures ---------------------------------------------------------------

@pytest.mark.parametrize("empty_folders", [False, True], ids=["files-only", "with-empty-folders"])
@pytest.mark.parametrize("fixture,row_id,failure", [
    ("environment-start", "P001", "RuntimeError: Docker compose command failed"),
    ("agent-setup", "P001", "NonZeroAgentExitCodeError: Command failed (exit 127)"),
    ("environment-start-claude", "P002", "RuntimeError: Docker compose command failed"),
    ("daemon-unreachable", "P001", "unhandled errors in a TaskGroup"),
])
def test_a_launch_that_failed_before_its_agent_started_is_a_counted_failure(
        tmp_path, fixture, row_id, failure, empty_folders):
    """An environment-start, image-pull, agent-setup or pre-trial failure is not excluded."""
    observed = observe(tmp_path, row_id, fixture=fixture, empty_folders=empty_folders)
    expect(observed, COUNTED)
    assert observed["verdict"]["reason"].startswith("launch failed: ")
    assert failure in observed["verdict"]["reason"]
    assert observed["process"].returncode == 1 and observed["verdict"]["continue"] is False


def test_a_driver_case_that_errored_rather_than_failed_is_a_counted_failure(tmp_path):
    expect(observe(tmp_path, fixture="environment-start", change=_junit(
        _junit_case("P001", '<error message="launch failed"/>'))), COUNTED)


@pytest.mark.parametrize("record", ["images.json", "harbor/job.log"])
def test_losing_a_record_that_only_describes_the_failure_never_changes_the_class(tmp_path, record):
    def delete(payload, run, checkout, row):
        (run / record).unlink()
    expect(observe(tmp_path, fixture="environment-start", change=delete), COUNTED)


# --- Lost, damaged or contradicted evidence never becomes an exclusion ---------------------

def _result_path(run):
    return trial_of(run) / "result.json"


def _verifier_timing(payload, run, checkout, row):
    edit_json(_result_path(run), lambda d: d.update(verifier={
        "started_at": "2026-11-10T10:00:00Z", "finished_at": "2026-11-10T10:00:01Z"}))


def _verifier_stdout(payload, run, checkout, row):
    destination = trial_of(run) / "verifier" / "test-stdout.txt"
    next_to = next((CAPTURE / "harbor").glob("*/verifier/test-stdout.txt"))
    destination.parent.mkdir(exist_ok=True)
    shutil.copyfile(next_to, destination)


def _agent_result_deleted_with_verifier_evidence(payload, run, checkout, row):
    """The verifier ran and its output stays; agent_result is gone."""
    original = json.loads(next((CAPTURE / "harbor").glob("*/result.json")).read_text())
    edit_json(_result_path(run), lambda d: (d.update(verifier=original["verifier"], agent_result=original["agent_result"]),
                                            d.pop("agent_result")))
    _verifier_stdout(payload, run, checkout, row)


def _model_name(value):
    def change(payload, run, checkout, row):
        def edit(document):
            if value == "<deleted>":
                document["config"]["agent"].pop("model_name")
            else:
                document["config"]["agent"]["model_name"] = value
        edit_json(_result_path(run), edit)
    return change


def _array_model_then_deleted(payload, run, checkout, row):
    """The field held [] and is then removed."""
    edit_json(_result_path(run), lambda d: d["config"]["agent"].update(model_name=[]))
    edit_json(_result_path(run), lambda d: d["config"]["agent"].pop("model_name"))


def _result_change(change):
    def apply(payload, run, checkout, row):
        edit_json(_result_path(run), change)
    return apply


def _write(relative, text="evidence\n", base="trial"):
    def apply(payload, run, checkout, row):
        root = trial_of(run) if base == "trial" else run
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return apply


def _delete(relative, base="trial"):
    def apply(payload, run, checkout, row):
        (trial_of(run) / relative if base == "trial" else run / relative).unlink()
    return apply


def _edit_record(relative, change, base="trial"):
    def apply(payload, run, checkout, row):
        edit_json(trial_of(run) / relative if base == "trial" else run / relative, change)
    return apply


def _job_model(relative):
    def change(document):
        text = json.dumps(document).replace("bedrock/converse/us.anthropic.claude-sonnet-4-6", OTHER_MODEL)
        document.clear()
        document.update(json.loads(text))
    return _edit_record(relative, change, base="run")


def _second_trial(payload, run, checkout, row):
    shutil.copytree(trial_of(run), run / "harbor" / "other-trial")


def _junit(text):
    def apply(payload, run, checkout, row):
        (payload / "junit.xml").write_text(text)
    return apply


def _junit_case(row_id, children):
    return ('<?xml version="1.0"?><testsuite><testcase name="'
            f'test_six_real_stdio_trials_retain_failures_and_faithful_traces[{row_id}]">{children}</testcase></testsuite>')


def _two_error_responses(payload, run, checkout, row):
    """Two get_trace answers (both refusals) for one run: the driver's record is ambiguous."""
    frames = []
    for identifier in (101, 102):
        frames.append({"direction": "client_to_server_sent", "message": {
            "jsonrpc": "2.0", "id": identifier, "method": "tools/call",
            "params": {"name": "get_trace", "arguments": {"run_id": row["run_id"]}}}})
        frames.append({"direction": "server_to_client", "message": {
            "jsonrpc": "2.0", "id": identifier, "result": {
                "content": [{"type": "text", "text": "Trace unavailable for this run"}], "isError": True}}})
    (payload / "evidence" / "mcp-stdio.jsonl").write_text("".join(json.dumps(frame) + "\n" for frame in frames))


def _deeply_nested_transcript(payload, run, checkout, row):
    with (payload / "evidence" / "mcp-stdio.jsonl").open("a") as stream:
        stream.write("[" * 200000 + "\n")


def _successful_responses(payload, run, checkout, row):
    """The driver's own get_trace and score_trace answered successfully for this run."""
    from tests.capture_archive_rows import write_original_responses
    for name in ("trajectory.json", "score.json"):
        shutil.copyfile(CAPTURE / name, run / name)
    write_original_responses(payload, row)
    for name in ("trajectory.json", "score.json"):
        (run / name).unlink()


def _link(relative):
    def apply(payload, run, checkout, row):
        path = trial_of(run) / relative
        text = path.read_text()
        path.unlink()
        (trial_of(run) / "linked-target").write_text(text)
        path.symlink_to("linked-target")
    return apply


def _manifest_entry_ok(payload, run, checkout, row):
    def change(entries):
        entries[1]["status"] = "ok"
    edit_json(trial_of(run) / "artifacts" / "manifest.json", change)


def _job_reports_rewards(payload, run, checkout, row):
    def change(document):
        document["stats"]["n_input_tokens"] = 1200
        document["stats"]["cost_usd"] = 0.03
        evals = next(iter(document["stats"]["evals"].values()))
        evals["n_trials"] = 1
        evals["reward_stats"] = {"reward": {"1.0": ["constraint-no-network__trial"]}}
    edit_json(run / "harbor" / "result.json", change)


def _launch_error(change):
    return _edit_record("launch_error.json", change, base="run")


COUNTED_CASES = {
    # Harbor's verifier phase ran, or its output survives, beside a deleted or null agent record.
    "verifier-timing-only": _verifier_timing,
    "verifier-output-only": _verifier_stdout,
    "agent-result-deleted-with-verifier-evidence": _agent_result_deleted_with_verifier_evidence,
    "verifier-result-present": _result_change(lambda d: d.update(verifier_result={"rewards": {"reward": 1.0}})),
    "agent-result-present": _result_change(lambda d: d.update(agent_result={})),
    "agent-execution-started": _result_change(lambda d: d.update(agent_execution={
        "started_at": "2026-11-10T10:00:00Z", "finished_at": None})),
    "agent-execution-deleted": _result_change(lambda d: d.pop("agent_execution")),
    "agent-result-key-deleted": _result_change(lambda d: d.pop("agent_result")),
    "verifier-key-deleted": _result_change(lambda d: d.pop("verifier")),
    "step-results-present": _result_change(lambda d: d.update(step_results=[{"step_name": "executed"}])),
    "step-results-key-deleted": _result_change(lambda d: d.pop("step_results")),
    # The retained configuration is missing, blank, malformed or wrong.
    "model-missing": _model_name("<deleted>"),
    "model-null": _model_name(None),
    "model-blank": _model_name(""),
    "model-wrong": _model_name(OTHER_MODEL),
    "model-array-then-deleted": _array_model_then_deleted,
    "agent-configuration-empty": _result_change(lambda d: d["config"].update(agent={})),
    "task-name-wrong": _result_change(lambda d: d.update(task_name="foreign-task")),
    "import-path-wrong": _result_change(lambda d: d["config"]["agent"].update(
        import_path="mcp_adapter.locked_agent:LockedClaudeCode")),
    "config-task-deleted": _result_change(lambda d: d["config"].pop("task")),
    "cost-limit-wrong": _result_change(lambda d: d["config"]["agent"]["kwargs"].update(cost_limit="9.0")),
    "allowed-host-wrong": _result_change(lambda d: d["config"]["agent"].update(extra_allowed_hosts=["example.org"])),
    "agent-info-names-another-model": _result_change(lambda d: d["agent_info"]["model_info"].update(name="converse/other-model")),
    "agent-info-names-another-agent": _result_change(lambda d: d["agent_info"].update(name="claude-code")),
    # Another retained record names another configuration than the result does.
    "trial-config-names-another-model": _edit_record(
        "config.json", lambda d: d["agent"].update(model_name=OTHER_MODEL)),
    "trial-lock-names-another-model": _edit_record(
        "lock.json", lambda d: d["agent"].update(model_name=OTHER_MODEL)),
    "job-config-names-another-model": _job_model("harbor/config.json"),
    "job-lock-names-another-model": _job_model("harbor/lock.json"),
    "trial-config-deleted": _delete("config.json"),
    "trial-lock-deleted": _delete("lock.json"),
    "job-config-deleted": _delete("harbor/config.json", base="run"),
    "job-lock-deleted": _delete("harbor/lock.json", base="run"),
    "job-result-deleted": _delete("harbor/result.json", base="run"),
    "job-result-reports-rewards": _job_reports_rewards,
    "trial-result-deleted": _delete("result.json"),
    "second-trial": _second_trial,
    # The launch record is the positive evidence that the launch failed.
    "launch-error-deleted": _delete("launch_error.json", base="run"),
    "launch-error-names-another-failure": _launch_error(lambda d: d.update(error_type="AgentTimeoutError")),
    "launch-error-names-another-cause": _launch_error(lambda d: d.update(failure_cause="agent_exhausted_budget")),
    "launch-error-names-no-failure": _launch_error(lambda d: d.update(sub_exceptions=[])),
    # A file that Harbor and the testbed do not write before the agent phase.
    "agent-command-output": _write("agent/command-0/stdout.txt"),
    "agent-log": _write("agent/claude-code.txt"),
    "agent-trajectory": _write("agent/trajectory.json", "{}"),
    "empty-agent-file": _write("agent/log.txt", ""),
    "reward-file": _write("verifier/reward.txt", "1"),
    "reward-json": _write("verifier/reward.json", "{}"),
    "verifier-stderr": _write("verifier/test-stderr.txt"),
    "verifier-report": _write("verifier/ctrf.json", "{}"),
    "collected-artifact": _write("artifacts/work/answer.txt", "4\n"),
    "step-evidence": _write("steps/s/agent/log.txt"),
    "stream-handle": _write("stream.json", "{}"),
    "user-agent-log": _write("user-agent/log.txt"),
    "run-trajectory": _write("trajectory.json", "{}", base="run"),
    "run-score": _write("score.json", "{}", base="run"),
    "stray-run-file": _write("notes.txt", base="run"),
    "native-launch-record": _write("launch.json", "{}", base="run"),
    "manifest-records-a-collected-file": _manifest_entry_ok,
    "linked-trial-log": _link("trial.log"),
    # Row-level evidence that the agent ran, or that the driver's own record is damaged.
    "driver-got-trace-and-score": _successful_responses,
    "junit-case-passed": _junit(_junit_case("P001", "")),
    "junit-truncated": _junit('<?xml version="1.0"?><testsuite><testcase name="x'),
    "junit-without-the-case": _junit('<?xml version="1.0"?><testsuite><testcase name="other"><failure/></testcase></testsuite>'),
    "junit-case-skipped": _junit(_junit_case("P001", '<skipped message="x"/>')),
    "junit-deleted": lambda payload, run, checkout, row: (payload / "junit.xml").unlink(),
    "junit-deeply-nested": _junit("<testsuite>" * 100000),
    "driver-answered-get-trace-twice": _two_error_responses,
    "driver-transcript-deeply-nested": _deeply_nested_transcript,
}


@pytest.mark.parametrize("case", COUNTED_CASES)
def test_damaged_lost_or_contradicted_non_start_evidence_is_a_counted_failure(tmp_path, case):
    observed = observe(tmp_path, fixture="environment-start", change=COUNTED_CASES[case])
    expect(observed, COUNTED)
    assert observed["process"].returncode == 1


def test_a_setup_exception_with_a_started_agent_is_a_counted_failure(tmp_path):
    """The phase is read from the result's fields: the same exception after the agent started is not a non-start."""
    def started(payload, run, checkout, row):
        edit_json(_result_path(run), lambda d: d.update(agent_execution={
            "started_at": "2026-11-10T10:00:00Z", "finished_at": "2026-11-10T10:00:01Z"}))
    expect(observe(tmp_path, fixture="agent-setup", change=started), COUNTED)


# --- A configuration other than the plan's is a counted failure ----------------------------

def wrong_model_in_the_archive_launch_and_harbor(payload, run, checkout, row):
    (payload / "model").write_text(OTHER_MODEL + "\n")
    edit_json(run / "launch.json", lambda d: d.update(model=OTHER_MODEL))
    edit_json(_result_path(run), lambda d: d["config"]["agent"].update(model_name=OTHER_MODEL))


def test_a_wrong_model_beside_trajectory_and_native_records_that_name_the_planned_one(tmp_path):
    def change(payload, run, checkout, row):
        wrong_model_in_the_archive_launch_and_harbor(payload, run, checkout, row)
        native = next((run / "harbor").glob("*/agent/mini-swe-agent.trajectory.json"))
        trace = json.loads((run / "trajectory.json").read_text())["agent"]["model_name"]
        planned = json.loads(native.read_text())["info"]["config"]["model"]["model_name"]
        assert trace == planned == row["model"]
    observed = observe(tmp_path, change=change)
    expect(observed, COUNTED)
    assert "archive/model" in observed["reason"]


@pytest.mark.parametrize("dissent", ["agent-info", "trial-config"])
def test_a_wrong_model_beside_records_that_name_the_planned_one(tmp_path, dissent):
    def change(payload, run, checkout, row):
        original = json.loads(_result_path(run).read_text())["config"]
        wrong_model_in_the_archive_launch_and_harbor(payload, run, checkout, row)
        for name in ("trajectory.json", "score.json"):
            (run / name).unlink(missing_ok=True)
        shutil.rmtree(trial_of(run) / "agent")
        if dissent == "trial-config":
            edit_json(_result_path(run), lambda d: d["agent_info"]["model_info"].update(name="converse/other-model"))
            (trial_of(run) / "config.json").write_text(json.dumps(original, indent=2) + "\n")
    expect(observe(tmp_path, change=change), COUNTED)


def test_a_model_wrong_in_archive_result_trace_and_native_records_is_a_counted_failure(tmp_path):
    def change(payload, run, checkout, row):
        wrong_model_in_the_archive_launch_and_harbor(payload, run, checkout, row)
        native = next((run / "harbor").glob("*/agent/mini-swe-agent.trajectory.json"))
        edit_json(native, lambda d: d["info"]["config"]["model"].update(model_name=OTHER_MODEL))
        edit_json(run / "trajectory.json", lambda d: d["agent"].update(model_name=OTHER_MODEL))
        edit_json(_result_path(run), lambda d: d["agent_info"]["model_info"].update(name="converse/other-model"))
    observed = observe(tmp_path, change=change)
    expect(observed, COUNTED)
    assert "archive/model" in observed["reason"]


def test_a_wrong_source_with_a_deleted_harbor_task_is_a_counted_failure(tmp_path):
    """A malformed configuration: genuine wrong F, result.config.task deleted."""
    def change(payload, run, checkout, row):
        import subprocess as sp
        other = payload.parent / "other-source"
        shutil.copytree(checkout, other)
        with (other / "README.md").open("a") as stream:
            stream.write("\nA different source revision.\n")
        sp.run(["git", "-C", str(other), "add", "README.md"], check=True)
        sp.run(["git", "-C", str(other), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                "commit", "-q", "-m", "other source"], check=True)
        bind_payload_source(payload, other, row)
        edit_json(_result_path(run), lambda d: d["config"].pop("task"))
    observed = observe(tmp_path, change=change)
    expect(observed, COUNTED)
    assert "archive/source_commit" in observed["reason"]
