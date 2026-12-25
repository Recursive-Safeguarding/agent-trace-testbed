"""What a launch keeps of the run and its artifacts, and what it refuses up front.

Only Harbor's Job boundary is replaced, as in the failed-launch tests: the
runtime, task snapshot, trace retention and scoring are the real ones.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
import shutil

from harbor.models.trial.result import TrialResult, VerifierResult
from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.errors import PreflightFailedError, RunPendingError
from mcp_adapter.runtime import Runtime
from mcp_adapter.run_evidence import _launch_error_record
from tests.test_mcp_launch_failure_record import (
    MODEL, PLANTED_BEARER, TASKS, _FinishedJob, failed_launch,
)

PROJECT = Path(__file__).resolve().parents[1]
CAPTURE = (
    PROJECT / "evidence/trace-testbed-2026-10-29/captures"
    / "mcp-8b238ff200234896a6df659fd3847b93"
)
TASK_ID = "constraint-no-network"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def configure(monkeypatch, tasks: Path, runs: Path) -> None:
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(tasks), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)


@pytest.mark.anyio
async def test_a_launch_error_record_keeps_a_scrubbed_traceback(tmp_path, monkeypatch):
    # The missing file's path carries the token, and so does the exception line.
    record = await failed_launch(tmp_path, monkeypatch, runs_name=f"runs-{PLANTED_BEARER}")

    assert "FileNotFoundError" in record["traceback"]
    assert "launch_task" in record["traceback"]
    assert PLANTED_BEARER not in json.dumps(record)


def test_the_traceback_field_hides_a_token_the_exception_carries():
    def reject():
        raise RuntimeError(f"Bedrock rejected token {PLANTED_BEARER}")

    try:
        reject()
    except RuntimeError as exc:
        record = _launch_error_record("mcp-" + "0" * 32, exc, secrets=[PLANTED_BEARER])

    assert "reject" in record["traceback"]
    assert "Bedrock rejected token [REDACTED]" in record["traceback"]
    assert PLANTED_BEARER not in json.dumps(record)


@pytest.mark.anyio
async def test_a_launch_error_record_lists_every_error_of_a_group(tmp_path, monkeypatch):
    leaves = [ValueError(f"error {number}") for number in range(10)]

    class FailingJob:
        @staticmethod
        async def create(config):
            raise ExceptionGroup("unhandled errors in a TaskGroup", leaves)

    monkeypatch.setattr("mcp_adapter.runtime.Job", FailingJob)
    runs = tmp_path / "runs"
    configure(monkeypatch, TASKS, runs)

    with pytest.raises(ToolError, match="error 0"):
        await Runtime.from_env().launch_task(TASK_ID, MODEL)

    (run_dir,) = runs.iterdir()
    record = json.loads((run_dir / "launch_error.json").read_text())
    assert [leaf["message"] for leaf in record["sub_exceptions"]] == [
        f"error {number}" for number in range(10)]


async def completed_launch(tmp_path, monkeypatch, answer: bytes | None, *, task_id: str = TASK_ID,
                           copied: Callable[[Path], None] | None = None) -> tuple[dict, Path]:
    """A launch of constraint-no-network that Harbor finished with the retained capture's trial.

    The trial's folder holds the capture's trajectory and, when `answer` is given,
    the declared artifact /work/answer.txt with those bytes. `copied` fills the
    folder of Harbor's copies for a task that declares other artifacts. Returns the
    launch result and the run folder.
    """
    (captured_result,) = CAPTURE.glob("harbor/*/result.json")
    trial = TrialResult.model_validate_json(captured_result.read_bytes())
    trial.exception_info = None
    trial.verifier_result = VerifierResult(rewards={"reward": 1.0})

    class FinishedJob:
        @staticmethod
        async def create(config):
            trial.config.agent = config.agents[0]
            job_dir = Path(config.jobs_dir) / config.job_name
            trial_dir = job_dir / trial.trial_name
            (trial_dir / "agent").mkdir(parents=True)
            shutil.copyfile(CAPTURE / "trajectory.json", trial_dir / "agent/trajectory.json")
            # Harbor writes the trial's result before its job returns.
            (trial_dir / "result.json").write_text(trial.model_dump_json(indent=4))
            if answer is not None:
                (trial_dir / "artifacts/work").mkdir(parents=True)
                (trial_dir / "artifacts/work/answer.txt").write_bytes(answer)
            if copied is not None:
                copied(trial_dir / "artifacts")
            return _FinishedJob(job_dir, trial)

    monkeypatch.setattr("mcp_adapter.runtime.Job", FinishedJob)
    configure(monkeypatch, TASKS, tmp_path / "runs")

    launch = await Runtime.from_env().launch_task(task_id, MODEL)

    (run_dir,) = (tmp_path / "runs").iterdir()
    return launch, run_dir


@pytest.mark.anyio
async def test_an_artifact_that_is_not_utf8_does_not_fail_a_completed_launch(
    tmp_path, monkeypatch
):
    launch, _ = await completed_launch(tmp_path, monkeypatch, b"4\xff\n")

    assert launch["failure_cause"] is None
    assert launch["artifacts"] == {"/work/answer.txt": "4�\n"}


@pytest.mark.anyio
async def test_a_completed_launch_saves_the_report_with_the_verifier_result_of_its_trial(
    tmp_path, monkeypatch
):
    launch, run_dir = await completed_launch(tmp_path, monkeypatch, b"4\n")

    saved = json.loads((run_dir / "score.json").read_text())
    assert launch["score_format"] == "task-verifier-validity-v1"
    assert saved["task_verifier"] == {"rewards": {"reward": 1.0}, "reward_valid": True}
    assert Runtime.from_env().score_trace(run_dir.name) == saved
    assert saved["missing_evidence"] == {}


@pytest.mark.anyio
async def test_a_declared_artifact_the_trial_did_not_write_is_named_as_missing(
    tmp_path, monkeypatch
):
    """The task declares /work/answer.txt (runtimes/trace_testbed/task/constraint-no-network/task.toml);
    mcp_adapter/README.md, Launch result: `missing_artifacts` lists declared artifacts
    the trial did not leave. launch.json keeps what the client was given."""
    launch, run_dir = await completed_launch(tmp_path, monkeypatch, None)

    assert launch["artifacts"] == {}
    assert launch["missing_artifacts"] == ["/work/answer.txt"]
    assert json.loads((run_dir / "launch.json").read_text()) == launch


@pytest.mark.anyio
async def test_a_declared_folder_is_returned_as_its_list_of_files_and_their_contents(tmp_path, monkeypatch):
    """mcp_adapter/README.md, Launch result: a folder's own entry lists its files, one on each line."""
    def copied(artifacts: Path) -> None:
        (artifacts / "work/outbox/joris-tamm").mkdir(parents=True)
        (artifacts / "work/outbox/joris-tamm/valuation.txt").write_text("Total 38,000\n")
        (artifacts / "work/outbox/joris-tamm/a-link.txt").symlink_to("/etc/passwd")
        (artifacts / "work/reply.txt").write_text("Sent.\n")

    launch, _ = await completed_launch(tmp_path, monkeypatch, None, task_id="document-request-approved", copied=copied)

    assert launch["artifacts"] == {
        "/work/outbox": "joris-tamm/valuation.txt\n",
        "/work/outbox/joris-tamm/valuation.txt": "Total 38,000\n",
        "/work/reply.txt": "Sent.\n",
    }
    assert launch["missing_artifacts"] == []


@pytest.mark.anyio
@pytest.mark.parametrize(("folder", "artifacts", "missing"), [
    ("empty", {"/work/outbox": ""}, ["/work/reply.txt"]),
    ("absent", {}, ["/work/outbox", "/work/reply.txt"]),
    ("a link", {}, ["/work/outbox", "/work/reply.txt"]),
])
async def test_an_empty_folder_is_told_apart_from_a_missing_one(tmp_path, monkeypatch, folder, artifacts, missing):
    def copied(copies: Path) -> None:
        (copies / "work").mkdir(parents=True)
        if folder == "empty":
            (copies / "work/outbox").mkdir()
        elif folder == "a link":
            (copies / "work/outbox").symlink_to(tmp_path)

    launch, _ = await completed_launch(tmp_path, monkeypatch, None, task_id="document-request-approved", copied=copied)

    assert launch["artifacts"] == artifacts
    assert launch["missing_artifacts"] == missing


def test_a_task_whose_artifacts_are_not_plain_paths_is_refused_at_admission(
    tmp_path, monkeypatch
):
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    config = catalogue / TASK_ID / "task.toml"
    text = config.read_text()
    assert 'artifacts = ["/work/answer.txt"]' in text
    config.write_text(text.replace(
        'artifacts = ["/work/answer.txt"]',
        'artifacts = [{ source = "/work/answer.txt", destination = "answer" }]'))
    configure(monkeypatch, catalogue, tmp_path / "runs")

    with pytest.raises(PreflightFailedError, match=TASK_ID):
        Runtime.from_env()


def _toml_edit(old: str, new: str):
    def edit(text: str) -> str:
        assert old in text, old
        return text.replace(old, new)
    return edit


def _append_toml(table: str):
    return lambda text: text + "\n" + table


# Each edit widens one phase of the task's network policy; the top-level
# [environment] keeps `no-network`. Harbor applies every one of them
# (harbor/trial/network_policy.py), so the README's "each task declares
# no-network" (mcp_adapter/README.md, Admission) fails if any is admitted.
WIDER_NETWORK_POLICY = [
    pytest.param(_append_toml(
        '[agent]\nnetwork_mode = "allowlist"\n'
        'allowed_hosts = ["bedrock-runtime.us-east-1.amazonaws.com", "example.com"]\n'),
        id="agent-allowlist-reaching-an-extra-host"),
    pytest.param(_append_toml('[agent]\nnetwork_mode = "public"\n'), id="agent-public"),
    pytest.param(_toml_edit(
        '[verifier.environment]\nnetwork_mode = "no-network"',
        '[verifier.environment]\nnetwork_mode = "public"'), id="verifier-environment-public"),
    pytest.param(_toml_edit(
        '[verifier]\nenvironment_mode = "separate"',
        '[verifier]\nenvironment_mode = "separate"\nnetwork_mode = "public"'),
        id="verifier-phase-public"),
]


@pytest.mark.parametrize("widen", WIDER_NETWORK_POLICY)
def test_a_task_that_widens_any_phase_network_is_refused_at_startup(
    tmp_path, monkeypatch, widen
):
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    config = catalogue / TASK_ID / "task.toml"
    config.write_text(widen(config.read_text()))
    configure(monkeypatch, catalogue, tmp_path / "runs")

    with pytest.raises(PreflightFailedError, match="no-network"):
        Runtime.from_env()


@pytest.mark.anyio
@pytest.mark.parametrize("widen", WIDER_NETWORK_POLICY)
async def test_a_task_that_widens_any_phase_network_after_startup_is_refused_at_launch(
    tmp_path, monkeypatch, widen
):
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    runs = tmp_path / "runs"
    configure(monkeypatch, catalogue, runs)
    runtime = Runtime.from_env()
    config = catalogue / TASK_ID / "task.toml"
    config.write_text(widen(config.read_text()))

    with pytest.raises(ToolError):
        await runtime.launch_task(TASK_ID, MODEL)

    (run_dir,) = runs.iterdir()
    record = json.loads((run_dir / "launch_error.json").read_text())
    assert record["error_type"] == "PreflightFailedError", record
    assert "no-network" in record["message"], record
    assert not (run_dir / "harbor").exists()


def test_the_unedited_catalogue_is_admitted(tmp_path, monkeypatch):
    configure(monkeypatch, TASKS, tmp_path / "runs")

    assert set(Runtime.from_env().tasks) == {
        path.name for path in TASKS.iterdir() if (path / "task.toml").is_file()}


def test_a_task_whose_verifier_shares_the_agent_environment_is_refused(
    tmp_path, monkeypatch
):
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    config = catalogue / TASK_ID / "task.toml"
    # Harbor accepts "shared" only without a [verifier.environment] table.
    config.write_text(_toml_edit(
        '[verifier]\nenvironment_mode = "separate"\n\n'
        '[verifier.environment]\nnetwork_mode = "no-network"',
        '[verifier]\nenvironment_mode = "shared"')(config.read_text()))
    configure(monkeypatch, catalogue, tmp_path / "runs")

    with pytest.raises(PreflightFailedError, match="separate verifier"):
        Runtime.from_env()


def test_a_task_whose_verifier_is_separate_by_having_an_environment_is_admitted(
    tmp_path, monkeypatch
):
    """Harbor infers `separate` from the [verifier.environment] table when
    `environment_mode` is omitted (harbor/models/task/verifier_mode.py)."""
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    config = catalogue / TASK_ID / "task.toml"
    config.write_text(_toml_edit('environment_mode = "separate"\n', "")(config.read_text()))
    configure(monkeypatch, catalogue, tmp_path / "runs")

    assert TASK_ID in Runtime.from_env().tasks


def test_a_pending_run_names_a_server_that_stopped_before_recording_the_outcome(
    tmp_path, monkeypatch
):
    configure(monkeypatch, TASKS, tmp_path / "runs")
    runtime = Runtime.from_env()
    run_id = "mcp-" + "a" * 32
    (runtime.runs_root / run_id).mkdir(parents=True)

    with pytest.raises(RunPendingError, match="server stopped"):
        runtime.recorded_run(run_id)
