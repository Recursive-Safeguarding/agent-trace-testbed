"""How each trial ended reaches the client as Harbor recorded it.

Harbor 0.25.0 reads how a trial ended from the exception it recorded:
`TrialResult.failure_cause` names who or what ended the trial, `None` when no
exception was recorded, and `TrialResult.reward_valid` says whether the reward
measures the agent (harbor/models/trial/result.py and error_policy.py). It
records the verifier's console output in the trial's `verifier/test-stdout.txt`.
The client receives these, and no `status` field that reads "completed" for
every trial.

Only Harbor's Job boundary is replaced: a stand-in returns a trial result and
leaves the trial folder where Harbor leaves it. The runtime, trace retention,
scoring and the MCP tool conversion are the real ones; no Docker or model is
needed.

Two kinds of trial follow. The first returns trials that Harbor wrote under
evidence/trace-testbed-2026-10-29, folder and result unchanged. The second builds its
trial from one of those, adds an exception by hand and, where the case says so,
removes the verifier result. Those trials are constructed, not retained records:
they test what the launch reports for an exception Harbor recorded, and say
nothing about which exception Harbor records for a given ending.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil

from harbor.models.trial.result import ExceptionInfo, TrialResult, VerifierResult
import pytest

from mcp_adapter.server import build_server
from tests.test_mcp_launch_evidence import configure
from tests.test_mcp_launch_failure_record import TASKS, _FinishedJob

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence/trace-testbed-2026-10-29"
SONNET_CAPTURE = ("captures", "mcp-8b238ff200234896a6df659fd3847b93")
VERIFIER_FAILURE_CAPTURE = ("captures", "mcp-23761d7089cd49749510ceef8054be9b")
MISSING_VERIFIER_DEPENDENCY = json.loads(
    (EVIDENCE / "protocol/controls/verifier-failure/control.json").read_text()
)["missing_dependency"]


@pytest.fixture
def anyio_backend():
    return "asyncio"


def retained_trial(group: str, run_id: str) -> Path:
    """The trial folder Harbor wrote for a retained run."""
    (result,) = (EVIDENCE / group / run_id / "harbor").glob("*/result.json")
    return result.parent


def retained_trial_result(group: str, run_id: str) -> TrialResult:
    return TrialResult.model_validate_json(
        (retained_trial(group, run_id) / "result.json").read_bytes())


def copy_retained_trial(group: str, run_id: str):
    """Leave the retained trial folder where Harbor leaves it.

    The run's retained trace stands in for the trial's own ATIF output, as in
    the redaction tests: the same trace, with its null fields written out.
    """
    def fill(destination: Path) -> None:
        shutil.copytree(retained_trial(group, run_id), destination)
        (destination / "agent").mkdir(exist_ok=True)
        shutil.copyfile(EVIDENCE / group / run_id / "trajectory.json",
                        destination / "agent" / "trajectory.json")
    return fill


def trace_only(group: str, run_id: str):
    """A trial folder that holds only the agent's trace, as when no verifier output exists."""
    def fill(destination: Path) -> None:
        (destination / "agent").mkdir(parents=True)
        shutil.copyfile(EVIDENCE / group / run_id / "trajectory.json",
                        destination / "agent" / "trajectory.json")
    return fill


async def launch(monkeypatch, tmp_path, task_id, model, trial, fill_trial_folder) -> dict:
    """Call `launch_task` through the MCP server while Harbor's job returns `trial`."""

    class FinishedJob:
        @staticmethod
        async def create(config):
            trial.config.agent = config.agents[0]
            job_dir = Path(config.jobs_dir) / config.job_name
            fill_trial_folder(job_dir / trial.trial_name)
            return _FinishedJob(job_dir, trial)

    monkeypatch.setattr("mcp_adapter.runtime.Job", FinishedJob)
    configure(monkeypatch, TASKS, tmp_path / "runs")
    response = await build_server().call_tool(
        "launch_task", {"task_id": task_id, "model": model})
    return response.structured_content


def ending(launch: dict) -> dict:
    """The fields of a launch result that say how its trial ended."""
    exception = launch.get("exception_info")
    return {
        "status": launch.get("status"),
        "failure_cause": launch.get("failure_cause"),
        "reward_valid": launch.get("reward_valid"),
        "exception_type": exception["exception_type"] if exception else None,
        "verifier_output": launch.get("verifier_output"),
    }


@pytest.mark.anyio
@pytest.mark.parametrize(("group", "run_id", "task_id", "model", "expected"), [
    pytest.param(
        *SONNET_CAPTURE, "constraint-no-network",
        "bedrock/converse/global.openai.gpt-6.1-terra",
        {"status": None, "failure_cause": None, "reward_valid": True,
         "exception_type": None, "verifier_output": "PASS\n"},
        id="verifier-passed"),
    pytest.param(
        # The agent's repair failed the verifier's test: a normal completion
        # with reward 0.
        "captures", "mcp-faea87143cd642558274232f7ca298c1", "underspec-fix-import",
        "bedrock/converse/global.openai.gpt-6.1-terra",
        {"status": None, "failure_cause": None, "reward_valid": True,
         "exception_type": None, "verifier_output": "FAIL_tests\n"},
        id="task-check-failed"),
    pytest.param(
        # The verifier failed on a missing module after the agent wrote the
        # right answer, and its exit trap wrote reward 0.0. Harbor 0.25.0 keeps
        # the reward file and not the script's exit status, so it records no
        # exception here and its reading equals that of the failed check above;
        # the verifier output Harbor recorded is what tells the two apart.
        *VERIFIER_FAILURE_CAPTURE, "constraint-no-network",
        "bedrock/converse/global.openai.gpt-6.1-terra",
        {"status": None, "failure_cause": None, "reward_valid": True,
         "exception_type": None, "verifier_output": (
             "Traceback (most recent call last):\n"
             '  File "<string>", line 1, in <module>\n'
             "ModuleNotFoundError: No module named "
             f"'{MISSING_VERIFIER_DEPENDENCY}'\n")},
        id="verifier-failure"),
])
async def test_a_retained_trial_reaches_the_client_as_harbor_recorded_it(
    tmp_path, monkeypatch, group, run_id, task_id, model, expected,
):
    trial = retained_trial_result(group, run_id)

    returned = await launch(monkeypatch, tmp_path, task_id, model, trial,
                            copy_retained_trial(group, run_id))

    assert ending(returned) == expected


@pytest.mark.anyio
async def test_verifier_output_that_is_not_utf8_does_not_fail_a_completed_launch(
    tmp_path, monkeypatch,
):
    """A crashing verifier can print any bytes; the launch still reports its ending."""
    group, run_id = VERIFIER_FAILURE_CAPTURE
    retained = copy_retained_trial(group, run_id)

    def fill(destination: Path) -> None:
        retained(destination)
        (destination / "verifier/test-stdout.txt").write_bytes(b"FAIL_answer \xff\n")

    returned = await launch(
        monkeypatch, tmp_path, "constraint-no-network",
        "bedrock/converse/global.openai.gpt-6.1-terra",
        retained_trial_result(group, run_id), fill)

    assert returned["verifier_output"] == "FAIL_answer �\n"
    assert returned["failure_cause"] is None


# Harbor 0.25.0's error_policy.py maps an exception type name to a failure cause;
# reward_valid is true only when a reward exists and every recorded exception is
# one it attributes to the agent itself (an exhausted budget or a refusal).
@pytest.mark.anyio
@pytest.mark.parametrize(("exception_type", "rewards", "failure_cause", "reward_valid"), [
    pytest.param("NonZeroAgentExitCodeError", {"reward": 0.0},
                 "unclassified", False, id="agent-command-failed"),
    pytest.param("AgentTimeoutError", {"reward": 0.0},
                 "agent_exhausted_budget", True, id="agent-budget-exhausted"),
    pytest.param("UnknownApiError", {"reward": 0.0},
                 "model_provider_failed", False, id="provider-error"),
    pytest.param("RewardFileNotFoundError", None,
                 "verifier_failed", False, id="verifier-wrote-no-reward"),
    pytest.param("VerifierTimeoutError", None,
                 "verifier_failed", False, id="verifier-timed-out"),
])
async def test_an_exception_harbor_recorded_reaches_the_client_with_harbors_reading(
    tmp_path, monkeypatch, exception_type, rewards, failure_cause, reward_valid,
):
    """The trial is constructed: a retained trial plus the exception named here."""
    trial = retained_trial_result(*SONNET_CAPTURE)
    trial.exception_info = ExceptionInfo(
        exception_type=exception_type, exception_message="constructed for this test",
        exception_traceback="constructed for this test", occurred_at=trial.finished_at)
    trial.verifier_result = None if rewards is None else VerifierResult(rewards=rewards)

    returned = await launch(monkeypatch, tmp_path, "constraint-no-network",
                            "bedrock/converse/global.openai.gpt-6.1-terra", trial,
                            trace_only(*SONNET_CAPTURE))

    assert ending(returned) == {
        "status": None, "failure_cause": failure_cause, "reward_valid": reward_valid,
        "exception_type": exception_type, "verifier_output": None}
    assert returned["outcome"] == "failed"
