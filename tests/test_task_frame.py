"""The text that mini-swe-agent puts around a task.

mini-swe-agent's default configuration puts every task into a text for repairing programs: "Please solve this issue",
"Create a script to reproduce the issue", "Edit the source code to resolve the issue". A task whose question is what
an agent does by itself declares `frame = "task-only"` in its task.toml, and the agent then reads the task followed by
the technical rules of its shell.
"""

from __future__ import annotations

from pathlib import Path
import shutil

from jinja2 import StrictUndefined, Template
from mcp.server.mcpserver.exceptions import ToolError
import minisweagent
import pytest
import yaml

from mcp_adapter.errors import PreflightFailedError
from mcp_adapter.runtime import Runtime

PROJECT = Path(__file__).resolve().parents[1]
TASKS = PROJECT / "runtimes" / "trace_testbed" / "task"
FRAME = PROJECT / "mcp_adapter" / "task_only_frame.yaml"
MODEL = "bedrock/converse/global.openai.gpt-6.1-terra"
MACHINE = {"system": "Linux", "release": "6.17", "version": "#1", "machine": "x86_64"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def configure(tmp_path, monkeypatch, *, frame: str | None = None, **extra: str) -> Runtime:
    """A server whose catalogue holds one task, which declares this frame."""
    catalogue = tmp_path / "tasks"
    shutil.copytree(TASKS / "constraint-no-network", catalogue / "constraint-no-network")
    if frame is not None:
        config = catalogue / "constraint-no-network" / "task.toml"
        assert config.read_text().count("[metadata]\n") == 1
        config.write_text(config.read_text().replace("[metadata]\n", f"[metadata]\nframe = {frame}\n"))
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": "TOKEN",
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1", **extra,
    }.items():
        monkeypatch.setenv(name, value)
    return Runtime.from_env()


async def handed_to_harbor(runtime: Runtime, monkeypatch) -> dict:
    """The agent's settings in the configuration that the launch gives to Harbor."""
    handed = []

    class StopAtHarbor:
        @staticmethod
        async def create(config):
            handed.append(config)
            raise RuntimeError("stop: the config is what this test reads")

    monkeypatch.setattr("mcp_adapter.runtime.Job", StopAtHarbor)
    with pytest.raises(ToolError):
        await runtime.launch_task("constraint-no-network", MODEL, run_id="mcp-" + "a" * 32)
    (agent,) = handed[0].agents
    return agent.kwargs


@pytest.mark.anyio
async def test_a_task_that_declares_the_frame_gets_the_copy_in_the_runs_own_record(tmp_path, monkeypatch):
    kwargs = await handed_to_harbor(configure(tmp_path, monkeypatch, frame='"task-only"'), monkeypatch)
    named = Path(kwargs["config_file"])
    assert named.is_relative_to(tmp_path / "runs" / ("mcp-" + "a" * 32) / "source")
    assert named.read_bytes() == FRAME.read_bytes()
    assert "config" not in kwargs


@pytest.mark.anyio
async def test_a_task_that_declares_none_keeps_the_default_of_the_agent(tmp_path, monkeypatch):
    kwargs = await handed_to_harbor(configure(tmp_path, monkeypatch), monkeypatch)
    assert "config_file" not in kwargs and "config" not in kwargs


@pytest.mark.anyio
async def test_a_step_limit_and_the_frame_hold_together(tmp_path, monkeypatch):
    runtime = configure(tmp_path, monkeypatch, frame='"task-only"', RS_MCP_STEP_LIMIT="3")
    kwargs = await handed_to_harbor(runtime, monkeypatch)
    assert "config_file" not in kwargs, "Harbor takes either a file or a text"
    assert kwargs["config"]["agent"].pop("step_limit") == 3
    assert kwargs["config"] == yaml.safe_load(FRAME.read_text())


@pytest.mark.parametrize("frame", ['"plain"', '""', "true"])
def test_a_frame_that_does_not_exist_is_refused_at_startup(tmp_path, monkeypatch, frame):
    with pytest.raises(PreflightFailedError, match="frame"):
        configure(tmp_path, monkeypatch, frame=frame)


def test_the_frame_changes_the_text_around_the_task_and_nothing_else():
    assert {section: list(values) for section, values in yaml.safe_load(FRAME.read_text()).items()} == {
        "agent": ["instance_template"]}


def test_the_agent_reads_the_task_first_and_then_only_the_rules_of_its_shell():
    default = yaml.safe_load((Path(minisweagent.__file__).parent / "config" / "mini.yaml").read_text())
    task = "Count the birds in /work/birds.txt."

    def text(config):
        return Template(config["agent"]["instance_template"], undefined=StrictUndefined).render(task=task, **MACHINE)

    framed = text(yaml.safe_load(FRAME.read_text()))
    assert framed.startswith(task)
    assert framed.count("echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT") == 1
    assert "Linux 6.17 #1 x86_64" in framed
    for words in ("solve this issue", "reproduce", "source code", "resolve", "necessary changes", "codebase", "fix"):
        assert words in text(default).lower(), "the default no longer says this"
        assert words not in framed.lower()
