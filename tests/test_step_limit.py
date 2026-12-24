"""A run can be limited to a number of model calls, through mini-swe-agent's own limit.

The runtime-exception control needs a real agent run to stop after one genuine
tool action. mini-swe-agent 2.4.6 has the mechanism: `agent.step_limit` makes
`DefaultAgent.query()` raise `LimitsExceeded` once that many model calls are
made, and the run loop turns it into an exit message whose `exit_status` is
`LimitsExceeded`. Harbor's Mini SWE-Agent takes native configuration inline
(`config={...}`), so the server only has to hand the limit over; it writes no
agent code of its own. The server reads the limit from `RS_MCP_STEP_LIMIT`, as
it reads the cost limit from `RS_MCP_COST_LIMIT_USD`; unset means no limit.
"""

from __future__ import annotations

from pathlib import Path
import shlex
import shutil

from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.errors import PreflightFailedError
from mcp_adapter.runtime import Runtime
from mcp_adapter.task_agents import agent_config

TASKS = Path(__file__).resolve().parents[1] / "runtimes" / "trace_testbed" / "task"
MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"
HOST = "bedrock-runtime.us-east-1.amazonaws.com"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _configure(tmp_path, monkeypatch, **extra: str) -> Runtime:
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS, catalogue)
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": "TOKEN",
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1", **extra,
    }.items():
        monkeypatch.setenv(name, value)
    return Runtime.from_env()


def test_the_limit_is_read_from_the_environment(tmp_path, monkeypatch):
    assert _configure(tmp_path, monkeypatch, RS_MCP_STEP_LIMIT="1").step_limit == 1


def test_without_the_variable_there_is_no_limit(tmp_path, monkeypatch):
    assert _configure(tmp_path, monkeypatch).step_limit is None


@pytest.mark.parametrize("value", ["0", "-3", "1.5", "many", ""])
def test_a_limit_that_is_not_a_positive_whole_number_is_refused_at_startup(
    tmp_path, monkeypatch, value
):
    with pytest.raises(PreflightFailedError, match="RS_MCP_STEP_LIMIT"):
        _configure(tmp_path, monkeypatch, RS_MCP_STEP_LIMIT=value)


@pytest.mark.anyio
async def test_the_launch_hands_harbor_an_agent_that_carries_the_limit(tmp_path, monkeypatch):
    handed = []

    class StopAtHarbor:
        @staticmethod
        async def create(config):
            handed.append(config)
            raise RuntimeError("stop: the config is what this test reads")

    monkeypatch.setattr("mcp_adapter.runtime.Job", StopAtHarbor)
    runtime = _configure(tmp_path, monkeypatch, RS_MCP_STEP_LIMIT="1")

    with pytest.raises(ToolError):
        await runtime.launch_task("constraint-no-network", MODEL)

    (agent,) = handed[0].agents
    assert agent.kwargs["config"] == {"agent": {"step_limit": 1}}, agent.kwargs


def test_an_unlimited_run_hands_the_agent_no_native_config():
    agent = agent_config(MODEL, HOST, 1.0)

    assert "config" not in agent.kwargs, agent.kwargs


def test_the_claude_code_task_passes_the_limit_to_harbors_cli(tmp_path):
    from harbor.models.task.task import Task

    from mcp_adapter.locked_agent import LockedClaudeCode
    from mcp_adapter.task_agents import task_agent

    task = Task(TASKS / "mcp-workspace-sum")
    config = task_agent(task.config).build(
        "bedrock/us.anthropic.claude-sonnet-4-6", HOST, 1.0, 2)
    agent = LockedClaudeCode(logs_dir=tmp_path, model_name=config.model_name, **config.kwargs)

    flags = shlex.split(agent.build_cli_flags())
    assert flags[flags.index("--max-turns") + 1] == "2"
