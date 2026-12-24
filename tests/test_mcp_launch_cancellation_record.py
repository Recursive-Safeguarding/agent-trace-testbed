"""A cancelled launch leaves one record, in one shape, whichever route wrote it.

A client that cancels `launch_task` while Harbor's job runs reaches the record
by one of two routes: the trial-ended hook, which Harbor runs while it finalizes
the cancelled trial and which retains the trace, or, when no such trial ended,
the cancellation handler in `launch_task` itself. Both writers must leave the
same record for the same event.

The tests cancel a running `launch_task` against a stand-in for Harbor's `Job`
at that boundary (the same stand-in the failed-launch tests use) and read the
file the caller finds. The live interruption control covers the real Harbor job.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

from harbor.models.trial.result import ExceptionInfo, TrialResult
import pytest

from mcp_adapter.runtime import Runtime
from tests.test_mcp_launch_failure_record import MODEL, PLANTED_BEARER, TASKS

PROJECT = Path(__file__).resolve().parents[1]
CAPTURED_TRAJECTORY = (
    PROJECT / "evidence" / "trace-testbed-2026-10-29" / "captures"
    / "mcp-6eb3026eed124eab8203a71697048013" / "trajectory.json"
)
CAPTURED_TRIAL_RESULT = (
    PROJECT / "evidence" / "trace-testbed-2026-10-29" / "captures"
    / "mcp-6eb3026eed124eab8203a71697048013" / "harbor"
    / "underspec-fix-import__bdXH4uu" / "result.json"
)
TRIAL = "constraint-no-network__cancelled"


@pytest.fixture
def anyio_backend():
    return "asyncio"


class RunningJob:
    """Harbor's Job as the adapter sees it while a client cancels the launch.

    `run` never returns. With `trial_ends_on_cancel`, it does what Harbor's trial
    does when cancelled: the agent phase ends (Harbor emits AGENT_END from a
    `finally`), the trial is finalized, and the trial-ended hook fires with the
    cancellation recorded as the trial's exception; the cancellation then
    propagates.
    """

    def __init__(self, job_dir: Path, trial_ends_on_cancel: bool) -> None:
        self.job_dir = job_dir
        self.running = asyncio.Event()
        self._trial_ends_on_cancel = trial_ends_on_cancel
        self._trial_ended_hooks = []
        self._agent_ended_hooks = []

    def on_trial_ended(self, hook) -> None:
        self._trial_ended_hooks.append(hook)

    def on_agent_ended(self, hook) -> None:
        self._agent_ended_hooks.append(hook)

    async def run(self):
        self.running.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError as cancelled:
            if self._trial_ends_on_cancel:
                result = TrialResult.model_validate_json(CAPTURED_TRIAL_RESULT.read_text())
                result.exception_info = ExceptionInfo.from_exception(cancelled)
                event = SimpleNamespace(
                    trial_name=TRIAL,
                    result=result,
                )
                for hook in self._agent_ended_hooks + self._trial_ended_hooks:
                    await hook(event)
            raise


@contextlib.asynccontextmanager
async def running_launch(tmp_path, monkeypatch, *, trial_ends_on_cancel: bool = True,
                         run_id: str | None = None):
    """A `launch_task` whose Harbor job is running; yields (runtime, launch, runs).

    The caller decides what happens next: read the run while it is pending,
    cancel it, or let the test end.
    """
    jobs = []

    class FakeJob:
        @staticmethod
        async def create(config):
            job_dir = Path(config.jobs_dir) / config.job_name
            agent_dir = job_dir / TRIAL / "agent"
            agent_dir.mkdir(parents=True)
            shutil.copyfile(CAPTURED_TRAJECTORY, agent_dir / "trajectory.json")
            job = RunningJob(job_dir, trial_ends_on_cancel)
            jobs.append(job)
            return job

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

    launch = asyncio.ensure_future(
        runtime.launch_task("constraint-no-network", MODEL, run_id=run_id))
    await asyncio.wait_for(_job_running(jobs), timeout=60)
    try:
        yield runtime, launch, runs
    finally:
        if not launch.done():
            launch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await launch


async def cancelled_launch(
    tmp_path, monkeypatch, *, trial_ends_on_cancel: bool, cancel_message: str | None = None,
    return_run_dir: bool = False,
):
    """Cancel a running `launch_task` and return the launch_error.json it left."""
    async with running_launch(
        tmp_path, monkeypatch, trial_ends_on_cancel=trial_ends_on_cancel
    ) as (_runtime, launch, runs):
        launch.cancel(msg=cancel_message)
        with pytest.raises(asyncio.CancelledError):
            await launch

        (run_dir,) = runs.iterdir()
        assert not (run_dir / "launch.json").exists()
        record = json.loads((run_dir / "launch_error.json").read_text())
    return (record, run_dir) if return_run_dir else record


async def _job_running(jobs: list) -> None:
    while not jobs:
        await asyncio.sleep(0.01)
    await jobs[0].running.wait()


@pytest.mark.anyio
async def test_a_cancellation_with_no_ended_trial_is_recorded_by_launch_task(
    tmp_path, monkeypatch
):
    """The job never returns and no trial hook fires."""
    record = await cancelled_launch(tmp_path, monkeypatch, trial_ends_on_cancel=False)

    assert record.get("failure_cause") == "cancelled", record
    assert "status" not in record, record
    assert record["task_id"] == "constraint-no-network"
    assert record["model"] == MODEL
    assert record["error_type"] == "CancelledError"
    assert record["trace_status"] == "unavailable"
    assert record["exception_info"] is not None, record
    assert record["exception_info"]["exception_type"] == "CancelledError"
    assert record.get("written_by") == "launch_task", record


@pytest.mark.anyio
async def test_a_cancelled_trial_is_recorded_by_its_hook_and_launch_task_keeps_it(
    tmp_path, monkeypatch
):
    """The route the live control takes: the hook retains the trace, and the later
    cancellation handler finds the record and leaves it as written."""
    record = await cancelled_launch(tmp_path, monkeypatch, trial_ends_on_cancel=True)

    assert record.get("failure_cause") == "cancelled", record
    assert "status" not in record, record
    assert record["task_id"] == "constraint-no-network"
    assert record["model"] == MODEL
    assert record["error_type"] == "CancelledError"
    assert record["trace_status"] == "retained"
    assert record["exception_info"]["exception_type"] == "CancelledError"
    assert record.get("written_by") == "trial_hook", record


@pytest.mark.anyio
async def test_both_routes_write_the_same_fields(tmp_path, monkeypatch):
    by_hook = await cancelled_launch(
        tmp_path / "hook", monkeypatch, trial_ends_on_cancel=True
    )
    by_launch_task = await cancelled_launch(
        tmp_path / "launch-task", monkeypatch, trial_ends_on_cancel=False
    )

    assert set(by_hook) == set(by_launch_task), (sorted(by_hook), sorted(by_launch_task))
    assert by_hook.get("written_by") != by_launch_task.get("written_by"), (by_hook, by_launch_task)


@pytest.mark.anyio
@pytest.mark.parametrize("trial_ends_on_cancel", [True, False], ids=["trial_hook", "launch_task"])
async def test_a_cancelled_launch_record_never_keeps_the_bedrock_token(
    tmp_path, monkeypatch, trial_ends_on_cancel
):
    """Both routes scrub the token, as the failure record does.

    A cancellation's message can echo a command line or URL that holds the token,
    and the record keeps the exception's message and traceback.
    """
    record = await cancelled_launch(
        tmp_path, monkeypatch, trial_ends_on_cancel=trial_ends_on_cancel,
        cancel_message=f"the client gave up while fetching https://example.invalid/?key={PLANTED_BEARER}",
    )

    text = json.dumps(record)
    assert "the client gave up" in text, "the message must reach the record for this test to mean anything"
    assert PLANTED_BEARER not in text, text
    assert "[REDACTED]" in text


@pytest.mark.anyio
async def test_a_cancelled_launch_leaves_an_image_record(tmp_path, monkeypatch):
    """A cancelled launch keeps an `images.json`, like a finished run.

    Harbor emits AGENT_END and END when a trial is cancelled, and the image hook
    is registered on both, so a cancelled launch records the agent container's
    identity when it resolves and a diagnostic when it does not. (The stand-in
    has no Docker; the agent container is recorded as unavailable, and the file
    exists.)
    """
    _, run_dir = await cancelled_launch(
        tmp_path, monkeypatch, trial_ends_on_cancel=True, return_run_dir=True)

    images = json.loads((run_dir / "images.json").read_text())

    assert set(images) == {"agent"}, images
    assert ("docker_config_id" in images["agent"]) != ("unavailable" in images["agent"])


@pytest.mark.anyio
async def test_a_failed_service_stop_does_not_replace_the_cancellation():
    """Cancellation stays the outcome when stopping the agent service fails,
    and the cancellation names the failed stop."""
    import asyncio

    from mcp_adapter.locked_agent import _run_with_cancelled_service_cleanup

    class DaemonGone:
        async def stop_service(self, name):
            raise RuntimeError("Cannot connect to the Docker daemon")

    async def cancelled_run():
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError) as raised:
        await _run_with_cancelled_service_cleanup(cancelled_run(), DaemonGone())
    notes = " ".join(getattr(raised.value, "__notes__", []))
    assert "RuntimeError: Cannot connect to the Docker daemon" in notes, notes


@pytest.mark.anyio
async def test_cancellation_stops_the_agent_service_and_only_that_service():
    """Harbor's agent container runs as its `main` compose service; a cancelled launch
    must stop that service before the trajectory is converted. The environment keeps
    track of what is running, so stopping another name leaves the agent running."""
    import asyncio

    from harbor.constants import MAIN_SERVICE_NAME
    from mcp_adapter.locked_agent import _run_with_cancelled_service_cleanup

    class Compose:
        def __init__(self):
            self.running = {MAIN_SERVICE_NAME}

        async def stop_service(self, name):
            if name not in self.running:
                raise RuntimeError(f"no such service: {name}")
            self.running.remove(name)

    async def cancelled_run():
        raise asyncio.CancelledError()

    environment = Compose()
    with pytest.raises(asyncio.CancelledError) as raised:
        await _run_with_cancelled_service_cleanup(cancelled_run(), environment)

    assert environment.running == set()
    assert getattr(raised.value, "__notes__", []) == []
