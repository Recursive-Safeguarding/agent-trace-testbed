"""A failed launch keeps the reason in its retained record.

The failure here is real and needs no Docker or network: the task's `task.toml`
disappears between catalogue validation and the launch, so Harbor cannot load the
task after the run directory exists. No model is called.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
from types import SimpleNamespace

from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.locked_agent import LockedMiniSweAgent
from mcp_adapter.runtime import Runtime

TASKS = Path(__file__).resolve().parents[1] / "runtimes" / "trace_testbed" / "task"
MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"
PLANTED_BEARER = "SECRET-BEDROCK-TOKEN"


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def failed_launch(tmp_path, monkeypatch, runs_name="runs") -> dict:
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    environment = {
        "RS_MCP_TASKS_PARENT": str(catalogue),
        "RS_MCP_RUNS_ROOT": str(tmp_path / runs_name),
        "RS_MCP_COST_LIMIT_USD": "1.0",
        "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1",
        "AWS_DEFAULT_REGION": "us-east-1",
    }
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()
    (catalogue / "constraint-no-network" / "task.toml").unlink()

    with pytest.raises(ToolError) as raised:
        await runtime.launch_task("constraint-no-network", MODEL)

    (run_dir,) = Path(environment["RS_MCP_RUNS_ROOT"]).iterdir()
    assert str(raised.value).startswith(f"Harbor launch {run_dir.name} failed")
    return json.loads((run_dir / "launch_error.json").read_text())


@pytest.mark.anyio
async def test_launch_error_record_keeps_the_exception_message(tmp_path, monkeypatch):
    record = await failed_launch(tmp_path, monkeypatch)
    assert record["error_type"] == "FileNotFoundError"
    assert "task.toml" in record["message"]


@pytest.mark.anyio
async def test_launch_error_record_never_keeps_the_bedrock_token(tmp_path, monkeypatch):
    # The missing file's path carries the token, as a command line or URL could.
    record = await failed_launch(tmp_path, monkeypatch, runs_name=f"runs-{PLANTED_BEARER}")
    assert "task.toml" in record["message"]
    assert PLANTED_BEARER not in json.dumps(record)


class _FinishedJob:
    """Harbor's Job as the adapter sees it: one trial that already ended.

    A trial whose environment never started ends so: Harbor completes it with
    the environment's own exception recorded and no agent directory. Docker
    produces that on a host; this is the same shape at the boundary.
    """

    def __init__(self, job_dir: Path, trial) -> None:
        self.job_dir = job_dir
        self._trial = trial

    def on_trial_ended(self, hook) -> None:
        pass

    def on_agent_ended(self, hook) -> None:
        pass

    async def run(self):
        return SimpleNamespace(trial_results=[self._trial])


@pytest.mark.anyio
async def test_a_trial_that_failed_before_the_agent_ran_keeps_its_own_exception(
    tmp_path, monkeypatch
):
    """The record names the trial's exception, not the missing trace it caused."""
    from harbor.models.trial.result import ExceptionInfo, TrialResult
    import yaml

    try:
        yaml.safe_load("services:\n  main: [\n")
    except yaml.YAMLError as exc:
        cause = exc
    trial = TrialResult.model_construct(
        trial_name="constraint-no-network__broken",
        exception_info=ExceptionInfo.from_exception(cause))

    class FakeJob:
        @staticmethod
        async def create(config):
            job_dir = Path(config.jobs_dir) / config.job_name
            job_dir.mkdir(parents=True, exist_ok=True)
            return _FinishedJob(job_dir, trial)

    monkeypatch.setattr("mcp_adapter.runtime.Job", FakeJob)
    runs = tmp_path / "runs"
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()

    with pytest.raises(ToolError) as raised:
        await runtime.launch_task("constraint-no-network", MODEL)

    (run_dir,) = runs.iterdir()
    record = json.loads((run_dir / "launch_error.json").read_text())
    causes = record.get("sub_exceptions") or []
    assert [cause["type"] for cause in causes] == [type(cause).__name__], record
    assert "while parsing a flow node" in causes[0]["message"], causes
    assert type(cause).__name__ in str(raised.value), str(raised.value)
    assert "FileNotFoundError" not in json.dumps(record) + str(raised.value)


@pytest.mark.anyio
async def test_the_launch_error_record_carries_harbors_reading_of_the_trials_exception(
    tmp_path, monkeypatch
):
    """An environment that would not start is Harbor's `sandbox_failed`, and retryable.

    Harbor's error table maps `EnvironmentStartTimeoutError` to that cause. The
    record names the trial's exception and Harbor's reading of it, as the
    cancelled record does.
    """
    from datetime import datetime, timezone

    from harbor.models.trial.result import ExceptionInfo, TrialResult

    trial = TrialResult.model_construct(
        trial_name="constraint-no-network__no-environment",
        exception_info=ExceptionInfo(
            exception_type="EnvironmentStartTimeoutError",
            exception_message="the environment did not start",
            exception_traceback="constructed for this test",
            occurred_at=datetime(2026, 11, 7, tzinfo=timezone.utc)))

    class FakeJob:
        @staticmethod
        async def create(config):
            job_dir = Path(config.jobs_dir) / config.job_name
            job_dir.mkdir(parents=True, exist_ok=True)
            return _FinishedJob(job_dir, trial)

    monkeypatch.setattr("mcp_adapter.runtime.Job", FakeJob)
    runs = tmp_path / "runs"
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ToolError):
        await Runtime.from_env().launch_task("constraint-no-network", MODEL)

    (run_dir,) = runs.iterdir()
    record = json.loads((run_dir / "launch_error.json").read_text())
    assert record["failure_cause"] == "sandbox_failed", record
    assert [cause["type"] for cause in record["sub_exceptions"]] == [
        "EnvironmentStartTimeoutError"], record


@pytest.mark.anyio
async def test_no_file_the_launch_leaves_holds_the_token(tmp_path, monkeypatch):
    """Harbor scrubs its trial folder but not the job's own log; the launch scrubs that too.

    A failed installed agent's message carries its captured output, and Harbor
    logs the message to job.log beside the trial folder.
    """
    from harbor.models.trial.result import ExceptionInfo, TrialResult

    try:
        raise RuntimeError(f"agent exited 1; stdout: AWS_BEARER_TOKEN_BEDROCK={PLANTED_BEARER}")
    except RuntimeError as exc:
        cause = exc
    trial = TrialResult.model_construct(
        trial_name="constraint-no-network__failed",
        exception_info=ExceptionInfo.from_exception(cause))

    class LoggingJob(_FinishedJob):
        async def run(self):
            (self.job_dir / "job.log").write_text(
                f"ERROR Trial constraint-no-network__failed failed: {cause}\n")
            return await super().run()

    class FakeJob:
        @staticmethod
        async def create(config):
            job_dir = Path(config.jobs_dir) / config.job_name
            job_dir.mkdir(parents=True, exist_ok=True)
            return LoggingJob(job_dir, trial)

    monkeypatch.setattr("mcp_adapter.runtime.Job", FakeJob)
    runs = tmp_path / "runs"
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()

    with pytest.raises(ToolError):
        await runtime.launch_task("constraint-no-network", MODEL)

    (run_dir,) = runs.iterdir()
    assert (run_dir / "harbor" / "job.log").is_file()
    holding = [path.relative_to(run_dir).as_posix() for path in run_dir.rglob("*")
               if path.is_file() and PLANTED_BEARER.encode() in path.read_bytes()]
    assert holding == [], holding


@pytest.mark.anyio
async def test_a_task_edited_after_startup_is_checked_again_at_launch(tmp_path, monkeypatch):
    """Launch checks the task files it copies, not the copy the server read at startup."""
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    runs = tmp_path / "runs"
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()
    config = catalogue / "constraint-no-network" / "task.toml"
    config.write_text(config.read_text().replace(
        '[environment]\nnetwork_mode = "no-network"', '[environment]\nnetwork_mode = "public"'))

    with pytest.raises(ToolError):
        await runtime.launch_task("constraint-no-network", MODEL)

    (run_dir,) = runs.iterdir()
    record = json.loads((run_dir / "launch_error.json").read_text())
    assert record["error_type"] == "PreflightFailedError", record
    assert "must declare no-network" in record["message"], record
    assert not (run_dir / "harbor").exists()


@pytest.mark.anyio
async def test_a_launch_refuses_code_that_changed_since_the_server_started(tmp_path, monkeypatch):
    """The run records the files on disk at launch; they must be the ones the server started with."""
    import dataclasses

    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    runs = tmp_path / "runs"
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    started = Runtime.from_env()
    assert "mcp_adapter/runtime.py" in started.implementation
    runtime = dataclasses.replace(started, implementation={
        **started.implementation, "mcp_adapter/runtime.py": "0" * 64})

    with pytest.raises(ToolError):
        await runtime.launch_task("constraint-no-network", MODEL)

    (run_dir,) = runs.iterdir()
    record = json.loads((run_dir / "launch_error.json").read_text())
    assert record["error_type"] == "PreflightFailedError", record
    assert "changed after the server started" in record["message"], record
    assert not (run_dir / "harbor").exists()


@pytest.mark.anyio
async def test_the_launch_hands_harbor_the_snapshot_module_and_harbor_accepts_it(tmp_path, monkeypatch):
    """The configuration launch_task gives Harbor names the run's own snapshot of
    durable_agent.py, with the hash the run records, and passes Harbor's preflight."""
    import hashlib

    from harbor.agents.factory import AgentFactory

    handed = {}

    class StopAtCreate:
        @staticmethod
        async def create(config):
            handed["config"] = config
            raise RuntimeError("stopped before any container")

    monkeypatch.setattr("mcp_adapter.runtime.Job", StopAtCreate)
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    runs = tmp_path / "runs"
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": PLANTED_BEARER,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()

    with pytest.raises(ToolError):
        await runtime.launch_task("constraint-no-network", MODEL)

    (run_dir,) = runs.iterdir()
    (agent,) = handed["config"].agents
    snapshot = run_dir / "source" / "implementation" / "mcp_adapter" / "durable_agent.py"
    assert agent.kwargs["durable_module"] == str(snapshot)
    recorded = json.loads((run_dir / "source_identity.json").read_text())["sha256"]
    assert recorded["implementation/mcp_adapter/durable_agent.py"] == \
        hashlib.sha256(snapshot.read_bytes()).hexdigest()
    AgentFactory.run_preflight(agent, skip_credential_checks=True)
    assert LockedMiniSweAgent.parse_options(agent.kwargs).durable_module == str(snapshot)
