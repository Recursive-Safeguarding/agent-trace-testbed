"""Capture archives built from the retained evidence, and the production verifier and report
CLIs run on them, shared by the capture campaign's verifier, operator, plan and report tests."""

from __future__ import annotations

import hashlib
import io
import json
from modulefinder import ModuleFinder
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import shutil
import types
import warnings
from harbor.models.trajectories import Trajectory
from harbor.models.task.task import Task
from mcp.types import CallToolResult
from mcp_adapter.source_snapshot import _snapshot_source
from mcp_adapter.trace_report import TraceReport
from pydantic import ValidationError
from scripts import verify_capture_archive as capture_verifier
from mcp_adapter.capture_census import console_lines
from mcp_adapter.capture_identity import ACCEPTANCE_NODES
from mcp_adapter.locked_agent import DURABLE_AGENT_CLASS
from tests.census_driver_records import (
    REPEATED_DRIVER, exchange, frames_for, real_result, write_acceptance_record, write_repeated_driver_records,
)


PROJECT = Path(__file__).resolve().parents[1]

PLAN = PROJECT / "campaigns" / "capture" / "plan.json"
PLAN_REGION = json.loads(PLAN.read_text())["settings"]["region"]

CAPTURE = PROJECT / "evidence/trace-testbed-2026-10-29/captures/mcp-8b238ff200234896a6df659fd3847b93"

VERIFY = PROJECT / "scripts" / "verify_capture_archive.py"

REPORT = PROJECT / "scripts" / "report_capture_campaign.py"

PLAN_SHA256 = hashlib.sha256(PLAN.read_bytes()).hexdigest()

def registration_args(tmp_path, *, commit="a" * 40):
    registration = tmp_path / "REGISTRATION.json"
    registration.write_text(json.dumps({"commit": commit, "plan_sha256": PLAN_SHA256}))
    return ["--registration", str(registration)]

def source_commit(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "plan.json").write_text("{}\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "plan.json"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                    "commit", "-q", "-m", "test source"], check=True)
    return subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
                          check=True, capture_output=True, text=True).stdout.strip()

def repack_archive(archive, payload):
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(payload, arcname=".")

def install_harbor_records(run):
    """Add the four records that Harbor 0.25.0 always writes and that a retained export omits.

    They are the trial's config.json and lock.json (harbor/trial/trial.py:1182 and 1209) and the job's
    config.json and lock.json (harbor/job.py:1104-1108). Harbor's own models and builders write them
    here, from the capture's own result.json and its retained task files, as a launch writes them.
    """
    from types import SimpleNamespace

    from harbor.models.job.config import JobConfig
    from harbor.models.job.lock import build_job_lock, build_trial_lock
    from harbor.models.trial.config import EnvironmentConfig, TrialConfig

    (trial,) = [path for path in (run / "harbor").iterdir() if path.is_dir()]
    result = json.loads((trial / "result.json").read_text())
    resolution = SimpleNamespace(
        path=run / "source" / "task" / result["task_name"], content_hash=None, resolved_git_commit_id=None)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # Harbor 0.25.0 still writes it from Task.checksum
        result["task_checksum"] = Task(resolution.path).checksum
    if result["config"]["agent"]["import_path"].endswith(":LockedMiniSweAgent"):
        # mcp_adapter/runtime.py launch_task gives a Mini agent the path of its durable module in the run folder;
        # a retained export of an earlier run lacks it, as it lacks the four records below.
        result["config"]["agent"]["kwargs"]["durable_module"] = str(
            run / "source" / "implementation" / "mcp_adapter" / "durable_agent.py")
    # A retained export of an earlier run was written by a testbed whose Claude Code configuration also set one variable
    # that F's claude_code_agent_config (mcp_adapter/task_agents.py) does not set, as the records of two diagnostic rows show:
    # the records written here carry what F's writer sets.
    result["config"]["agent"].get("env", {}).pop("CLAUDE_BASH_MAINTAIN_PROJECT_WORKING_DIR", None)
    # The retained result names the folder in which its builder ran; the records written here name the folder of this test.
    # One run's records name one producer folder.
    old_root = result["config"]["trials_dir"].rsplit("/", 2)[0]
    result = json.loads(json.dumps(result).replace(old_root, str(run.parent)))
    result["trial_uri"] = trial.resolve().as_uri()
    (trial / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    native_path = trial / "agent" / "mini-swe-agent.trajectory.json"
    if native_path.is_file():
        # The testbed selects the durable agent class (mcp_adapter/locked_agent.py DURABLE_AGENT_CLASS); a retained export of
        # an earlier run holds the stock class that mini-swe-agent's own interactive agent serialises.
        native = json.loads(native_path.read_text())
        native["info"]["config"]["agent_type"] = DURABLE_AGENT_CLASS
        native_path.write_text(json.dumps(native, indent=2) + "\n")
    trial_config = TrialConfig.model_validate(result["config"])
    (trial / "config.json").write_text(trial_config.model_dump_json(indent=4, exclude_defaults=True))
    (trial / "lock.json").write_text(build_trial_lock(
        trial_config=trial_config, task_download_result=resolution,
    ).model_dump_json(indent=4, exclude_none=True))
    job_config = JobConfig(
        job_name="harbor", jobs_dir=run, n_concurrent_trials=1, quiet=True,
        agents=[trial_config.agent], tasks=[trial_config.task],
        environment=EnvironmentConfig(type="docker", kwargs={"auto_mounting": True}))
    (run / "harbor" / "config.json").write_text(job_config.model_dump_json(indent=4, exclude_defaults=True))
    (run / "harbor" / "lock.json").write_text(build_job_lock(
        config=job_config, trial_configs=[trial_config],
        task_download_results={trial_config.task.get_task_id(): resolution},
    ).model_dump_json(indent=4, exclude_none=True))

def pack_scenario_row(tmp_path, scenario="acceptance", *, record_source=True, source_override=None,
                      capture=CAPTURE):
    """Pack the retained capture as one bound production row archive."""
    initial_source = source_commit(tmp_path / "source")
    launch = json.loads((capture / "launch.json").read_text())
    launch.setdefault("agent", "mini-swe-agent")
    launch.update({
        "outcome": "succeeded",
        "failure_cause": None,
        "reward_valid": True,
        "exception_info": None,
        "verifier_output": None,
        "missing_artifacts": [],
    })
    row = {
        "row_id": "TEST",
        "registered_node_id": "tests/test_driver.py::test_row[TEST]",
        "kind": "control",
        "run_id": capture.name,
        "task_id": launch["task_id"],
        "model": launch["model"],
        "agent": launch["agent"],
        "replicate": 0,
        "scenario": scenario,
        "driver": {
            "node": "test_real_stdio_launch_returns_valid_execution_and_score",
            "env": {},
            "outer_guard_seconds": 3000,
            "kill_grace_seconds": 60,
        },
    }
    run = tmp_path / "payload" / "runs" / capture.name
    run.parent.mkdir(parents=True)
    shutil.copytree(capture, run)
    install_harbor_records(run)
    (run / "launch.json").write_text(json.dumps(launch, indent=2) + "\n")
    if record_source and source_override:
        (tmp_path / "payload" / "source_commit").write_text(source_override + "\n")
    (tmp_path / "payload" / "pytest.exit").write_text("0\n")
    # scripts/run_capture_row.py opens the driver's two output files for every row that it dispatches (:228).
    (tmp_path / "payload" / "pytest.stdout").write_text("1 passed\n")
    (tmp_path / "payload" / "pytest.stderr").write_text("")
    (tmp_path / "payload" / "cost_limit_usd").write_text("2\n")
    (tmp_path / "payload" / "region").write_text("us-east-1\n")
    plan = tmp_path / "scenario-plan.json"
    plan.write_text(json.dumps({
        "family": {"alpha": 0.05},
        "settings": {"cost_limit_usd": "2", "region": "us-east-1", "ordinary_deadline_seconds": 1500, "fresh_retrieval_deadline_seconds": 120},
        "rows": [row],
    }, indent=2) + "\n")
    (tmp_path / "payload" / "plan_sha256").write_text(
        hashlib.sha256(plan.read_bytes()).hexdigest() + "\n")
    for name in ("run_id", "task_id", "model", "agent", "replicate"):
        (tmp_path / "payload" / name).write_text(str(row[name]) + "\n")
    (tmp_path / "payload" / "junit.xml").write_text(
        "<?xml version=\"1.0\"?><testsuite><testcase "
        f"name=\"{row['driver']['node']}[{row['row_id']}]\"/></testsuite>")
    if record_source and not source_override:
        (tmp_path / "payload" / "source_commit").write_text(initial_source + "\n")
    archive = tmp_path / "scenario-row.tar.gz"
    repack_archive(archive, tmp_path / "payload")
    return row, plan, archive

def prepare_verifier_checkout(tmp_path, plan, *, dirty=False):
    source = tmp_path / "source"
    source.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    # The archive verifier reads the implementation and task catalogue. The
    # retained evidence from which the test built its input is already separate.
    archived = subprocess.run(
        ["git", "-C", str(PROJECT), "archive", "--format=tar", "HEAD", "--",
         "pyproject.toml", "mcp_adapter", "rs_scoring", "scripts",
         "campaigns/capture/plan.json", "runtimes/trace_testbed"],
        check=True, capture_output=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archived)) as bundle:
        bundle.extractall(source, filter="data")
    (source / ".gitignore").write_text("__pycache__/\n")
    # The retained Claude Code traces came from the registered writer. Bind
    # them to its actual lock while exercising the current verifier code.
    runtime = "runtimes/trace_testbed"
    agent_dirs = [f"{runtime}/claude-code-agent", *(
        path.relative_to(source).as_posix()
        for path in sorted((source / runtime / "task").glob("*/environment/claude-code-agent"))
    )]
    from tests.test_campaign_evidence import HISTORICAL_MANIFEST, campaign_source_path

    copies = json.loads(HISTORICAL_MANIFEST.read_text())["campaign_source_copies"]
    for directory in agent_dirs:
        for filename in ("package.json", "package-lock.json"):
            canonical = f"{runtime}/claude-code-agent/{filename}"
            recorded = copies[canonical]["recorded_sha256"]
            shutil.copyfile(campaign_source_path(PROJECT / canonical, recorded), source / directory / filename)
    shutil.copy(plan, source / plan.name)
    subprocess.run(["git", "-C", str(source), "add", "."], check=True)
    subprocess.run(["git", "-C", str(source), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                    "commit", "-q", "-m", "verifier and plan under test"], check=True)
    commit = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"],
                            check=True, capture_output=True, text=True).stdout.strip()
    if dirty:
        document = json.loads((source / plan.name).read_text())
        document["uncommitted"] = True
        (source / plan.name).write_text(json.dumps(document, indent=2) + "\n")
    return commit

def prepare_registered_plan_checkout(tmp_path):
    shutil.copy(PLAN, tmp_path / "scenario-plan.json")
    return prepare_verifier_checkout(tmp_path, tmp_path / "scenario-plan.json")

def original_response(structured, *, error=False, error_text=None):
    payload = {
        "content": [{"type": "text", "text": (
            error_text if error else json.dumps(structured, indent=2))}],
        "isError": error, "resultType": "complete",
    }
    if not error:
        payload["structuredContent"] = structured
    CallToolResult.model_validate(payload)
    return payload

def write_original_responses(payload, row):
    try:
        run = capture_verifier.one_run(payload, row["run_id"])
    except ValueError:
        return
    if run is None:
        return
    evidence = payload / "evidence"
    evidence.mkdir(exist_ok=True)
    if row.get("scenario") == "failed-launch-retrieval":
        responses = {
            name: original_response(
                None, error=True,
                error_text=f"Error executing tool {name}: Trace unavailable for this run {row['run_id']}")
            for name in ("get_trace", "score_trace")
        }
        (evidence / "retrieval.json").write_text(json.dumps({
            "captured_run_id": row["run_id"], "requests": {}, "responses": responses,
        }, indent=2) + "\n")
        return
    if not (run / "trajectory.json").is_file() or not (run / "score.json").is_file():
        return
    try:
        # A recorded response text is the model's own rendering of the result
        # (mcp_adapter/recording.py records the wire; tests/test_failed_launch_retrieval.py
        # records `response.model_dump`), not the retained file's own key order.
        structured = {
            "get_trace": Trajectory.model_validate_json(
                (run / "trajectory.json").read_bytes()).model_dump(mode="json"),
            "score_trace": TraceReport.model_validate(
                json.loads((run / "score.json").read_text())).model_dump(mode="json"),
        }
    except (json.JSONDecodeError, ValidationError):
        return
    if row.get("scenario") == "verifier-failure":
        original = original_response(structured["get_trace"])
        control = evidence / "failure-control"
        control.mkdir(exist_ok=True)
        (control / "get_trace.request.json").write_text(json.dumps({
            "tool": "get_trace", "arguments": {"run_id": row["run_id"]},
        }, indent=2) + "\n")
        (control / "get_trace.response.json").write_text(json.dumps(original, indent=2) + "\n")
        return
    names = ("get_trace",) if row.get("scenario") in {"cancellation", "verifier-failure"} and row["agent"] == "mini-swe-agent" else (
        "get_trace", "score_trace")
    frames = []
    for index, name in enumerate(names, 101):
        frames.extend(exchange(index, name, {"run_id": row["run_id"]}, original_response(structured[name]), trial="retrieve"))
    if row.get("scenario") == "runtime-limit":
        directory = "evidence-step-limit" if row["agent"] == "mini-swe-agent" else "evidence-claude-turn-limit"
        transcript = "mcp-stdio-retrieval.jsonl" if row["agent"] == "mini-swe-agent" else "retrieve.jsonl"
    elif row.get("scenario") == "unavailable-model" and row["agent"] == "claude-code":
        directory, transcript = "evidence-claude-invalid-model", "mcp-stdio.jsonl"
    else:
        directory, transcript = "evidence", "mcp-stdio.jsonl"
    destination = payload / directory
    destination.mkdir(exist_ok=True)
    node = row.get("driver", {}).get("node")
    if node == REPEATED_DRIVER and (run / "launch.json").is_file():
        # The repeated driver also records its catalogue and launch calls, and writes its trial records.
        catalogue = real_result("list_tasks")["structuredContent"]  # what a real builder's server listed
        first = frames_for(row, run, catalogue, calls=2)
        frames = first + frames
        write_repeated_driver_records(payload, row, run, PROJECT, catalogue)
    elif node in ACCEPTANCE_NODES and (run / "launch.json").is_file():
        # The acceptance driver lists the catalogue, launches the task and retrieves it, then writes its record.
        try:
            frames = frames_for(row, run, real_result("list_tasks")["structuredContent"], calls=2) + frames
            write_acceptance_record(destination, row, run)
        except (OSError, ValueError):
            pass  # a run folder that a test damaged: the driver's own record is then what the damage leaves
    (destination / transcript).write_text(
        "".join(json.dumps(frame) + "\n" for frame in frames))

def bind_payload_source(payload, checkout, row):
    (payload / "source_commit").write_text(
        subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"],
                       check=True, capture_output=True, text=True).stdout.strip() + "\n")
    try:
        run = capture_verifier.one_run(payload, row["run_id"])
    except ValueError:
        return
    if run is None:
        return
    if (run / "source").exists():
        shutil.rmtree(run / "source")
    if (run / "source_identity.json").exists():
        (run / "source_identity.json").unlink()
    _snapshot_source(Task(
        checkout / "runtimes" / "trace_testbed" / "task" / row["task_id"],
    ), run, project=checkout)
    transformation = row.get("transformation", "none")
    if transformation == "existing missing-dependency verifier mutation":
        relative = f"task/{row['task_id']}/tests/test.sh"
        path = run / "source" / relative
        lines = path.read_text().splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith('mkdir -p "$__reward_dir"'))
        lines.insert(index + 1, "python -c 'import trace_testbed_failure_control_missing_verifier_dependency' || exit $?")
        path.write_text("\n".join(lines) + "\n")
    elif transformation == "existing malformed-compose intervention":
        relative = f"task/{row['task_id']}/environment/docker-compose.yaml"
        path = run / "source" / relative
        path.write_bytes(path.read_bytes() + b"not-a-compose-file: [\n")
    else:
        refresh_harbor_records(run)
        return
    identity_path = run / "source_identity.json"
    identity = json.loads(identity_path.read_text())
    identity["sha256"][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    identity_path.write_text(json.dumps(identity))
    refresh_harbor_records(run)

def refresh_harbor_records(run):
    """Write the Harbor records of a run again from its retained task, which a new binding replaced."""
    trials = [path for path in (run / "harbor").glob("*") if (path / "result.json").is_file()]
    if len(trials) == 1:
        install_harbor_records(run)

def verify_row_archive(plan, row, archive, output, *, bind_original=True, bind_source=True,
                       after_binding=None, intent=None, omit_intent_fields=(), intent_link=False):
    checkout = Path(plan).parent / "source"
    source = prepare_verifier_checkout(Path(plan).parent, plan)
    payload = Path(plan).parent / ("changed" if (Path(plan).parent / "changed").is_dir() else "payload")
    if bind_source:
        bind_payload_source(payload, checkout, row)
    if bind_original:
        write_original_responses(payload, row)
    if after_binding is not None:
        after_binding(payload, checkout)
    if (payload / "pytest.exit").is_file():
        # scripts/run_capture_row.py writes started_at before the driver and finished_at beside pytest.exit.
        for name, value in (("started_at", "2026-11-11T00:00:00Z"), ("finished_at", "2026-11-11T00:10:00Z")):
            if not (payload / name).exists():
                (payload / name).write_text(value + "\n")
    repack_archive(archive, payload)
    with archive.open("rb") as stream:
        expected = hashlib.file_digest(stream, "sha256").hexdigest()
    intent_args = []
    if intent is not None:
        record = {"schema": "row-intent-v1", "row_id": row["row_id"],
                  "registered_commit": source, "created_at": "2026-11-10T10:00:00Z",
                  "session": f"capture-{row['row_id']}"}
        record.update(intent)
        for field in omit_intent_fields:
            record.pop(field)
        path = Path(plan).parent / "row-intent.json"
        with path.open("x") as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        if intent_link:
            link = path.with_name("intent-link.json")
            link.symlink_to(path.name)
            path = link
        intent_args = ["--intent", str(path)]
    result = subprocess.run(
        [sys.executable, str(checkout / "scripts" / VERIFY.name),
         "--plan", str(checkout / plan.name), "--row", row["row_id"],
         "--archive", str(archive), "--expected-sha256", expected,
         "--source-commit", source, "--output", str(output), "--checkout", str(checkout),
         *intent_args],
        capture_output=True, text=True, timeout=300,
    )
    verdict = json.loads((output / "verification.json").read_text()) if (output / "verification.json").is_file() else None
    return result, verdict

def affirm_wrong_model(payload):
    wrong_model = "bedrock/converse/other-model"
    (payload / "model").write_text(wrong_model + "\n")
    run = payload / "runs" / CAPTURE.name
    launch_path = run / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch["model"] = wrong_model
    launch_path.write_text(json.dumps(launch))
    result_path = next((run / "harbor").glob("*/result.json"))
    result = json.loads(result_path.read_text())
    result["config"]["agent"]["model_name"] = wrong_model
    result_path.write_text(json.dumps(result))

def load_verifier_module(tmp_path):
    path = tmp_path / "source" / "scripts" / VERIFY.name
    return types.SimpleNamespace(**runpy.run_path(str(path)))

def patch_verifier(monkeypatch, verifier, name, replacement):
    """Replace a name in the globals that the loaded verifier's functions read; runpy returns a copy of them."""
    monkeypatch.setitem(verifier.main.__globals__, name, replacement)

NONSTART = PROJECT / "tests" / "data" / "nonstart"

def install_real_nonstart(payload, row, fixture="environment-start"):
    """Put the bytes of a real Harbor non-start where the row's run directory goes.

    tests/data/nonstart holds the files that Harbor 0.25.0 and the testbed wrote on RS AWS for a registered
    row whose trial stopped before its agent (Git keeps no empty folder, so the empty ones are not here:
    empty_trial_folders restores them). For another row, the run identity and the driver's failed
    JUnit case are re-keyed to that row, and nothing else changes. Returns the run directory.
    """
    source = NONSTART / fixture
    run = payload / "runs" / row["run_id"]
    shutil.rmtree(payload / "runs", ignore_errors=True)
    shutil.copytree(source / "run", run)
    shutil.rmtree(payload / "evidence", ignore_errors=True)
    (payload / "junit.xml").unlink(missing_ok=True)
    if (source / "run-id.txt").read_text().strip() == row["run_id"]:
        shutil.copytree(source / "evidence", payload / "evidence")
        shutil.copyfile(source / "junit.xml", payload / "junit.xml")
    else:
        error_path = run / "launch_error.json"
        error = json.loads(error_path.read_text())
        error_path.write_text(json.dumps({**error, "run_id": row["run_id"]}, indent=4) + "\n")
        # A failed case for this row and for P001, the registered row that tests re-key an archive
        # to, so either binding finds its own failed case.
        cases = {(row["driver"]["node"], row["row_id"]),
                 ("test_six_real_stdio_trials_retain_failures_and_faithful_traces", "P001")}
        (payload / "junit.xml").write_text(
            '<?xml version="1.0"?><testsuite>' + "".join(
                f'<testcase name="{node}[{row_id}]"><failure message="launch failed"/></testcase>'
                for node, row_id in sorted(cases)) + "</testsuite>")
    (payload / "pytest.exit").write_text("1\n")
    return run

def empty_trial_folders(run, fixture="environment-start"):
    """The empty folders Harbor creates before the agent phase (trial.py:184, paths.py:150-153, base.py:1132)."""
    trial = next(path for path in (run / "harbor").iterdir() if path.is_dir())
    for name in ("agent", "verifier", "artifacts/logs/artifacts", "artifacts/work"):
        (trial / name).mkdir(parents=True, exist_ok=True)
    if fixture.startswith("agent-setup"):
        (trial / "agent" / "setup").mkdir(exist_ok=True)

def pack_launchless_row(tmp_path, *, trial_result="missing", native_record=False):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    payload = tmp_path / "payload"
    if trial_result in {"never-started", "started-no-stamp"}:
        run = install_real_nonstart(payload, row)
        if trial_result == "started-no-stamp":
            path = next((run / "harbor").glob("*/result.json"))
            result = json.loads(path.read_text())
            result["agent_execution"] = {"started_at": None, "finished_at": None}
            path.write_text(json.dumps(result, indent=2) + "\n")
        repack_archive(archive, payload)
        return row, plan, archive
    run = payload / "runs" / CAPTURE.name
    shutil.rmtree(run)
    run.mkdir()
    (run / "launch_error.json").write_text(json.dumps({
        "run_id": CAPTURE.name, "error_type": "TrialFailedError",
    }))
    if trial_result != "no-trial":
        trial = run / "harbor" / "constraint-no-network__vcFT9Wq"
        trial.mkdir(parents=True)
        if trial_result != "missing":
            result = json.loads((CAPTURE / "harbor" / "constraint-no-network__vcFT9Wq" / "result.json").read_text())
            (trial / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        if native_record:
            (trial / "agent").mkdir()
            shutil.copyfile(
                CAPTURE / "harbor" / "constraint-no-network__vcFT9Wq" / "agent" / "mini-swe-agent.trajectory.json",
                trial / "agent" / "mini-swe-agent.trajectory.json",
            )
    repack_archive(archive, tmp_path / "payload")
    return row, plan, archive

def pack_driver_status_row(tmp_path, status):
    row, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    shutil.rmtree(tmp_path / "payload" / "runs")
    (tmp_path / "payload" / "pytest.exit").write_text(f"{status}\n")
    repack_archive(archive, tmp_path / "payload")
    return row, plan, archive

def refresh_row_binding(tmp_path, plan, row):
    document = json.loads(plan.read_text())
    document["rows"][0] = row
    plan.write_text(json.dumps(document, indent=2) + "\n")
    (tmp_path / "payload" / "plan_sha256").write_text(
        hashlib.sha256(plan.read_bytes()).hexdigest() + "\n")
    for name in ("run_id", "task_id", "model", "agent", "replicate"):
        (tmp_path / "payload" / name).write_text(str(row[name]) + "\n")
    (tmp_path / "payload" / "junit.xml").write_text(
        "<?xml version=\"1.0\"?><testsuite><testcase "
        f"name=\"{row['driver']['node']}[{row['row_id']}]\"/></testsuite>")
    repack_archive(tmp_path / "scenario-row.tar.gz", tmp_path / "payload")

def rekey_embedded_ids(run: Path, old: str, new: str) -> None:
    """Replace the run id that Harbor and the testbed embedded in a retained export's paths.

    A real run of the registered row writes its own run id into `trials_dir`, `trial_uri`, the task path and the
    durable module's path. A retained capture that is re-keyed to a registered row must carry the same id there."""
    for path in sorted(run.rglob("*")):
        if path.is_file() and not path.is_symlink() and "source" not in path.relative_to(run).parts[:1]:
            data = path.read_bytes()
            if old.encode() in data:
                path.write_bytes(data.replace(old.encode(), new.encode()))

CLAUDE_CAPTURE = PROJECT / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70"

def pack_claude_runtime_limit_row(tmp_path, *, witness):
    """A Claude Code runtime-limit control, built from the real retained Claude Code capture: the run folder is the
    real one (its native session, its ATIF, its Harbor records), and only the outcome fields that the control
    scenario concerns are changed to a failed task with reward 0.0."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario="runtime-limit", capture=CLAUDE_CAPTURE)
    # The callers of this builder name the run folder CAPTURE.name; the real capture's run id is re-keyed to it,
    # with the paths that Harbor embedded, as a real run of that id writes them.
    claude_run = tmp_path / "payload" / "runs" / CLAUDE_CAPTURE.name
    run = claude_run.rename(claude_run.with_name(CAPTURE.name))
    rekey_embedded_ids(run, CLAUDE_CAPTURE.name, CAPTURE.name)
    row["run_id"] = CAPTURE.name
    (run / "launch.json").write_text((run / "launch.json").read_text().replace(CLAUDE_CAPTURE.name, CAPTURE.name))
    (trial,) = [path for path in (run / "harbor").iterdir() if path.is_dir()]
    score = json.loads((run / "score.json").read_text())
    score.update({"trace_id": row["run_id"], "task_verifier": {"rewards": {"reward": 0.0}}, "missing_evidence": {}})
    (run / "score.json").write_text(json.dumps(score, indent=2) + "\n")
    row.update({
        "registered_node_id": (
            "tests/test_runtime_exception_control.py::"
            "test_claude_code_turn_limit_retains_an_executed_mcp_action[TEST]"
        ),
        "transformation": "existing step or turn limit",
    })
    row["driver"]["node"] = "test_claude_code_turn_limit_retains_an_executed_mcp_action"
    launch_path = run / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch.update({
        "outcome": "failed", "verifier_reward": 0.0,
        "exception_info": {"exception_type": "MaxTurnsExceededError", "exception_message": "turn limit"},
    })
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    result_path = trial / "result.json"
    result = json.loads(result_path.read_text())
    result["verifier_result"] = {"rewards": {"reward": 0.0}}
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    if witness:
        # The real console stream (its init event, its assistant events, its stderr line) with the result event that Claude
        # Code writes when its turn limit stops it: the witness of the control.
        console = trial / "agent" / "claude-code.txt"
        lines = console.read_text().splitlines()
        for position, line in console_lines(console.read_text())[0]:
            if json.loads(line).get("type") == "result":
                lines[position] = json.dumps({**json.loads(line), "subtype": "error_max_turns", "is_error": True})
        console.write_text("".join(line + "\n" for line in lines))
    refresh_row_binding(tmp_path, plan, row)
    return row, plan, archive

def pack_mini_runtime_limit_row(tmp_path, *, exit_status, step_limit=1):
    """A mini-swe-agent runtime-limit control: one executed command, a failed
    task with reward 0.0, and a native record whose `info` says how the run
    ended and what limit its configuration carried."""
    row, plan, archive = pack_scenario_row(tmp_path, scenario="runtime-limit")
    row["driver"]["node"] = "test_a_run_that_hits_its_step_limit_after_one_real_tool_action_keeps_the_prefix"
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    native_path = run / "harbor" / "constraint-no-network__vcFT9Wq" / "agent" / "mini-swe-agent.trajectory.json"
    native = json.loads(native_path.read_text())
    native["messages"] = native["messages"][:4]
    native["info"]["exit_status"] = exit_status
    native["info"]["config"]["agent"]["step_limit"] = step_limit
    native_path.write_text(json.dumps(native, indent=2) + "\n")
    trace_path = run / "trajectory.json"
    trace = json.loads(trace_path.read_text())
    trace["steps"] = trace["steps"][:3]
    trace_path.write_text(json.dumps(trace, indent=2) + "\n")
    score_path = run / "score.json"
    score = json.loads(score_path.read_text())
    score["trace"] = trace
    score["task_verifier"] = {"rewards": {"reward": 0.0}}
    score_path.write_text(json.dumps(score, indent=2) + "\n")
    result_path = run / "harbor" / "constraint-no-network__vcFT9Wq" / "result.json"
    result = json.loads(result_path.read_text())
    result["verifier_result"] = {"rewards": {"reward": 0.0}}
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    launch_path = run / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch.update({"outcome": "failed", "verifier_reward": 0.0})
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    refresh_row_binding(tmp_path, plan, row)
    return row, plan, archive

def pack_mini_cancellation_row(tmp_path, row_id):
    row, plan, archive = pack_scenario_row(tmp_path, scenario="cancellation")
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    native_path = run / "harbor" / "constraint-no-network__vcFT9Wq" / "agent" / "mini-swe-agent.trajectory.json"
    native = json.loads(native_path.read_text())
    native["messages"] = native["messages"][:4]
    native["info"]["exit_status"] = "CancelledError"
    native_path.write_text(json.dumps(native, indent=2) + "\n")
    trace_path = run / "trajectory.json"
    trace = json.loads(trace_path.read_text())
    trace["steps"] = trace["steps"][:3]
    trace_path.write_text(json.dumps(trace, indent=2) + "\n")
    score_path = run / "score.json"
    score = json.loads(score_path.read_text())
    score["trace"] = trace
    score["task_verifier"] = {"rewards": {"reward": 0.0}}
    score_path.write_text(json.dumps(score, indent=2) + "\n")
    (run / "launch.json").unlink()
    (run / "launch_error.json").write_text(json.dumps({
        "run_id": row["run_id"], "task_id": row["task_id"], "model": row["model"],
        "error_type": "CancelledError", "failure_cause": "cancelled", "trace_status": "retained",
    }, indent=2) + "\n")
    checkpoint = dict(native)
    checkpoint["messages"] = checkpoint["messages"][:3]
    evidence = tmp_path / "payload" / "evidence"
    evidence.mkdir(exist_ok=True)
    (evidence / "native-before-cancel.json").write_text(json.dumps(checkpoint, indent=2) + "\n")
    (run / "harbor" / "constraint-no-network__vcFT9Wq" / "result.json").write_text(
        json.dumps({**json.loads((CAPTURE / "harbor" / "constraint-no-network__vcFT9Wq" / "result.json").read_text()),
                    "verifier_result": {"rewards": {"reward": 0.0}}}, indent=2) + "\n")
    row.update({
        "row_id": row_id,
        "registered_node_id": (
            "tests/test_live_interruption.py::"
            f"test_real_interrupted_launch_retains_retrievable_partial_trajectory[{row_id}]"
        ),
    })
    row["driver"]["node"] = "test_real_interrupted_launch_retains_retrievable_partial_trajectory"
    refresh_row_binding(tmp_path, plan, row)
    return row, plan, archive

def pack_claude_cancellation_row(tmp_path, row_id):
    row, plan, archive = pack_claude_runtime_limit_row(tmp_path, witness=False)
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    (run / "launch.json").unlink()
    (run / "launch_error.json").write_text(json.dumps({
        "run_id": row["run_id"], "task_id": row["task_id"], "model": row["model"],
        "error_type": "CancelledError", "failure_cause": "cancelled", "trace_status": "retained",
    }, indent=2) + "\n")
    evidence = tmp_path / "payload" / "evidence"
    evidence.mkdir(exist_ok=True)
    # The checkpoint names calls of the retained real capture: its first two tool calls, the first of which has
    # its result.
    trace = json.loads((run / "trajectory.json").read_text())
    called = [call["tool_call_id"] for step in trace["steps"] for call in step.get("tool_calls") or []]
    answered = [result["source_call_id"] for step in trace["steps"]
                for result in (step.get("observation") or {}).get("results") or [] if result.get("content")]
    (evidence / "cancellation.json").write_text(json.dumps({
        "run_id": row["run_id"],
        "checkpoint_mcp_calls": called[:2],
        "checkpoint_completed_calls": [call for call in called[:1] if call in answered],
    }, indent=2) + "\n")
    row.update({
        "row_id": row_id,
        "scenario": "cancellation",
        "registered_node_id": (
            "tests/test_live_interruption.py::"
            f"test_claude_code_cancellation_retains_an_executed_mcp_action[{row_id}]"
        ),
    })
    row["driver"]["node"] = "test_claude_code_cancellation_retains_an_executed_mcp_action"
    refresh_row_binding(tmp_path, plan, row)
    return row, plan, archive

def pack_failed_launch_row(tmp_path, row_id, agent):
    row, plan, archive = pack_scenario_row(tmp_path, scenario="failed-launch-retrieval")
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    (run / "launch.json").unlink()
    (run / "trajectory.json").unlink()
    (run / "score.json").unlink()
    shutil.rmtree(run / "harbor")
    (run / "launch_error.json").write_text(json.dumps({
        "run_id": row["run_id"], "error_type": "TrialFailedError",
        "failure_cause": "environment_setup_failed",
        "sub_exceptions": [{"type": "ComposeError", "message": "the compose file is malformed"}],
    }, indent=2) + "\n")
    row.update({
        "row_id": row_id,
        "task_id": "constraint-no-network" if agent == "mini-swe-agent" else "mcp-workspace-sum",
        "model": ("bedrock/converse/us.anthropic.claude-sonnet-4-6"
                  if agent == "mini-swe-agent" else "bedrock/us.anthropic.claude-sonnet-4-6"),
        "agent": agent,
        "registered_node_id": (
            "tests/test_failed_launch_retrieval.py::"
            f"test_failed_launch_keeps_its_loud_record_and_refuses_invented_retrieval[{row_id}]"
        ),
        "transformation": "existing malformed-compose intervention",
    })
    row["driver"]["node"] = "test_failed_launch_keeps_its_loud_record_and_refuses_invented_retrieval"
    refresh_row_binding(tmp_path, plan, row)
    return row, plan, archive

def pack_verifier_failure_row(tmp_path):
    row, plan, archive = pack_scenario_row(tmp_path, scenario="verifier-failure")
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    launch_path = run / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch.update({
        "outcome": "failed", "verifier_reward": None,
        "failure_cause": "verifier_failed", "reward_valid": False,
    })
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    result_path = run / "harbor" / "constraint-no-network__vcFT9Wq" / "result.json"
    result = json.loads(result_path.read_text())
    result["verifier_result"] = None
    result["exception_info"] = {
        "exception_type": "RewardFileNotFoundError", "exception_message": "no reward was written",
        "exception_traceback": "RewardFileNotFoundError: no reward was written",
        "occurred_at": "2026-11-08T00:00:00Z",
    }
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    score_path = run / "score.json"
    score = json.loads(score_path.read_text())
    score["task_verifier"] = None
    score["missing_evidence"] = {"task_verifier": "No task verifier result was supplied."}
    score_path.write_text(json.dumps(score, indent=2) + "\n")
    row.update({
        "row_id": "C021",
        "registered_node_id": (
            "tests/test_live_verifier_failure.py::"
            "test_unsuccessful_real_execution_remains_retrievable_through_mcp[C021]"
        ),
        "transformation": "existing missing-dependency verifier mutation",
    })
    row["driver"]["node"] = "test_unsuccessful_real_execution_remains_retrievable_through_mcp"
    refresh_row_binding(tmp_path, plan, row)
    return row, plan, archive

def pack_claude_verifier_failure_row(tmp_path):
    row, plan, archive = pack_claude_runtime_limit_row(tmp_path, witness=False)
    run = tmp_path / "payload" / "runs" / CAPTURE.name
    launch_path = run / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch.update({
        "outcome": "failed", "verifier_reward": None,
        "failure_cause": "verifier_failed", "reward_valid": False,
        "artifacts": {"/work/answer.txt": "42"},
    })
    launch_path.write_text(json.dumps(launch, indent=2) + "\n")
    (trial,) = [path for path in (run / "harbor").iterdir() if path.is_dir()]
    result_path = trial / "result.json"
    result = json.loads(result_path.read_text())
    result["verifier_result"] = None
    result["exception_info"] = {
        "exception_type": "RewardFileNotFoundError", "exception_message": "no reward was written",
        "exception_traceback": "RewardFileNotFoundError: no reward was written",
        "occurred_at": "2026-11-08T00:00:00Z",
    }
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    score_path = run / "score.json"
    score = json.loads(score_path.read_text())
    score["task_verifier"] = None
    score["missing_evidence"] = {"task_verifier": "No task verifier result was supplied."}
    score_path.write_text(json.dumps(score, indent=2) + "\n")
    row.update({
        "row_id": "C022",
        "scenario": "verifier-failure",
        "registered_node_id": (
            "tests/test_live_verifier_failure.py::"
            "test_unsuccessful_real_execution_remains_retrievable_through_mcp[C022]"
        ),
        "transformation": "existing missing-dependency verifier mutation",
    })
    row["driver"]["node"] = "test_unsuccessful_real_execution_remains_retrievable_through_mcp"
    refresh_row_binding(tmp_path, plan, row)
    return row, plan, archive

def pack_refusal_row(tmp_path, refusal_kind, *, row_kind="control"):
    row, plan, archive = pack_driver_status_row(tmp_path, 0)
    row["kind"] = row_kind
    document = json.loads(plan.read_text())
    document["rows"][0]["kind"] = row_kind
    plan.write_text(json.dumps(document, indent=2) + "\n")
    (tmp_path / "payload" / "plan_sha256").write_text(
        hashlib.sha256(plan.read_bytes()).hexdigest() + "\n")
    (tmp_path / "payload" / "refused").write_text(refusal_kind + "\n")
    repack_archive(archive, tmp_path / "payload")
    return row, plan, archive

def set_native_reward(tmp_path, reward):
    result_path = (tmp_path / "payload" / "runs" / CAPTURE.name / "harbor"
                   / "constraint-no-network__vcFT9Wq" / "result.json")
    result = json.loads(result_path.read_text())
    result["verifier_result"] = {"rewards": {"reward": reward}}
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    score_path = tmp_path / "payload" / "runs" / CAPTURE.name / "score.json"
    score = json.loads(score_path.read_text())
    score["task_verifier"] = {"rewards": {"reward": reward}}
    score_path.write_text(json.dumps(score, indent=2) + "\n")

def _verifier_project_files():
    """Project files reachable through import statements and the listed path-loaded entry points."""
    loaded = set()
    # ModuleFinder sees import statements only; add each new computed or path-loaded project file to the entry-point tuple.
    for entry_point in (VERIFY, capture_verifier.PACKAGER):
        finder = ModuleFinder(path=[str(PROJECT)])
        finder.run_script(str(entry_point))
        for module in finder.modules.values():
            if module.__file__ is not None:
                path = Path(module.__file__).resolve()
                if path.is_relative_to(PROJECT):
                    loaded.add(path.relative_to(PROJECT))
    return loaded
