"""Model-free checks of launch formatting and launcher diagnostics.

The format check consumes the retained real Sonnet trial, not a new execution.
"""

from pathlib import Path
import subprocess

import pytest


PROJECT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("cost", [None, ""])
def test_launcher_requires_configured_cost_before_starting_server(tmp_path, cost):
    environment = {
        "PATH": "/usr/bin:/bin",
        "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes/trace_testbed/task"),
        "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
    }
    if cost is not None:
        environment["RS_MCP_COST_LIMIT_USD"] = cost

    result = subprocess.run(
        ["bash", str(PROJECT / "scripts/run_mcp_adapter_server.sh")],
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "RS_MCP_COST_LIMIT_USD: Set the configured per-launch cost limit." in result.stderr
    assert not (tmp_path / "runs").exists()


def test_completed_launch_formats_the_real_sonnet_capture():
    from harbor.models.trial.result import TrialResult

    from mcp_adapter.run_evidence import format_completed_launch

    capture = (PROJECT / "evidence/trace-testbed-2026-10-29/captures" /
               "mcp-8b238ff200234896a6df659fd3847b93")
    trials = list(capture.glob("harbor/*/result.json"))
    assert len(trials) == 1
    trial = TrialResult.model_validate_json(trials[0].read_bytes())
    answer = (trials[0].parent / "artifacts/work/answer.txt").read_text()

    launch = format_completed_launch(
        run_id=capture.name,
        task_id=trial.task_name,
        model=trial.config.agent.model_name,
        trial=trial,
        artifacts={"/work/answer.txt": answer},
        missing_artifacts=[],
        verifier_output=None,
    )

    assert launch["agent"] == "mini-swe-agent"
    assert launch["provider_route"] == "Bedrock Runtime Converse"
    assert launch["failure_cause"] is None
    assert launch["reward_valid"] is True
    assert launch["outcome"] == "succeeded"
    assert launch["verifier_reward"] == 1
    assert launch["exception_info"] is None
    assert launch["run_id"] == "mcp-8b238ff200234896a6df659fd3847b93"
    assert launch["task_id"] == "constraint-no-network"
    assert launch["model"] == "bedrock/converse/us.anthropic.claude-sonnet-4-6"
    assert launch["artifacts"] == {"/work/answer.txt": "4"}
    assert launch["missing_artifacts"] == []


def test_completed_launch_names_the_claude_code_route_for_an_mcp_task():
    """A launch record names what ran: the agent and the Bedrock API it called.

    The trial is a real Claude Code trial, given the configuration that
    launch_task builds for an MCP task in place of the stock one it ran with.
    """
    import json

    from harbor.models.trial.result import TrialResult

    from mcp_adapter.task_agents import claude_code_agent_config
    from mcp_adapter.run_evidence import format_completed_launch

    capture = PROJECT / "tests/data/claude-code-mcp-trial"
    trial = TrialResult.model_validate_json((capture / "result.json").read_bytes())
    model = "bedrock/us.anthropic.claude-sonnet-4-6"
    trial.config.agent = claude_code_agent_config(
        model, "bedrock-runtime.us-east-1.amazonaws.com", 1.0)

    launch = format_completed_launch(
        run_id="mcp-" + "0" * 32, task_id="mcp-workspace-sum", model=model,
        trial=trial, artifacts={"/work/answer.txt": "42"}, missing_artifacts=[],
        verifier_output=None,
    )

    assert launch["agent"] == "claude-code"
    assert launch["provider_route"] == "Bedrock Runtime InvokeModel"
    assert launch["outcome"] == "succeeded"
    assert launch["verifier_reward"] == 1
    json.dumps(launch)


def test_an_exception_recorded_on_a_step_makes_the_launch_a_failed_one():
    """`outcome` reads the exceptions Harbor's own `failure_cause` reads.

    Harbor records a handled failure of a multi-step trial on the step, not on
    the trial (`TrialResult.failure_cause` and `reward_valid` take both). A
    correct reward beside such an exception is not a success.
    """
    from datetime import datetime, timezone

    from harbor.models.trial.result import (
        ExceptionInfo, StepResult, TrialResult, VerifierResult)

    from mcp_adapter.run_evidence import format_completed_launch

    capture = (PROJECT / "evidence/trace-testbed-2026-10-29/captures" /
               "mcp-8b238ff200234896a6df659fd3847b93")
    (result,) = capture.glob("harbor/*/result.json")
    trial = TrialResult.model_validate_json(result.read_bytes())
    trial.exception_info = None
    trial.verifier_result = VerifierResult(rewards={"reward": 1.0})
    trial.step_results = [StepResult(
        step_name="step-1",
        exception_info=ExceptionInfo(
            exception_type="AgentTimeoutError", exception_message="constructed for this test",
            exception_traceback="constructed for this test",
            occurred_at=datetime(2026, 11, 7, tzinfo=timezone.utc)))]

    launch = format_completed_launch(
        run_id=capture.name, task_id=trial.task_name,
        model=trial.config.agent.model_name, trial=trial,
        artifacts={}, missing_artifacts=[], verifier_output=None,
    )

    assert launch["failure_cause"] == "agent_exhausted_budget"
    assert launch["reward_valid"] is True
    assert launch["verifier_reward"] == 1.0
    assert launch["outcome"] == "failed"
