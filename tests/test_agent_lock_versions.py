"""The agent versions come from the hash-locked agent requirements, nowhere else.

runtimes/trace_testbed/requirements-agent.txt is the one place that names the Mini SWE-Agent,
LiteLLM and MCP releases the agent container installs. The container's version check
and the version Harbor is told to run must follow a change to that file.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import re
import shlex
import subprocess
import sys

import pytest

from mcp_adapter import locked_agent
from mcp_adapter.locked_agent import LockedMiniSweAgent
from mcp_adapter.task_agents import agent_config, claude_code_agent_config
from tests.test_durable_capture import RecordingEnvironment

LOCK = Path(__file__).resolve().parents[1] / "runtimes" / "trace_testbed" / "requirements-agent.txt"
CHECKED = ("mini-swe-agent", "litellm", "mcp")
BUMPED = "9.9.9"


def pinned_in_file(lock: Path, package: str) -> str:
    match = re.search(rf"^{re.escape(package)}==(\S+)", lock.read_text(), re.MULTILINE)
    assert match, f"{package} is not pinned in {lock}"
    return match.group(1)


@pytest.fixture
def bumped_lock(tmp_path, monkeypatch):
    """Point the adapter at a copy of the lock where one release is raised."""

    def bump(package: str) -> Path:
        copy = tmp_path / "requirements-agent.txt"
        copy.write_text(re.sub(
            rf"^{re.escape(package)}==\S+", f"{package}=={BUMPED}", LOCK.read_text(),
            count=1, flags=re.MULTILINE,
        ))
        monkeypatch.setattr(locked_agent, "AGENT_REQUIREMENTS", copy)
        return copy

    return bump


def container_check(tmp_path) -> str:
    """The Python source that install() asks the agent container to run.

    install() also provisions the durable agent module; the version check is
    the command that starts with the importlib.metadata probe.
    """
    agent = LockedMiniSweAgent(
        logs_dir=tmp_path, model_name="bedrock/converse/anthropic.claude-sonnet-4-6",
        version=pinned_in_file(LOCK, "mini-swe-agent"),
        durable_module=str(Path(__file__).resolve().parents[1] / "mcp_adapter" / "durable_agent.py"),
    )
    commands = []

    async def record(environment, command, **kwargs):
        commands.append(command)

    # install() runs its lock check and import verification as the agent user
    # and its module provisioning with setup privileges; record both routes.
    agent.exec_as_agent = record
    agent.exec_as_root = record
    asyncio.run(agent.install(environment=RecordingEnvironment()))
    (command,) = [c for c in commands if "from importlib.metadata import version" in c]
    interpreter, flag, source, *rest = shlex.split(command)
    assert (interpreter, flag) == ("/opt/mini-swe-agent/bin/python", "-c")
    return source


def run_check(source: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", source], capture_output=True, text=True, check=False
    )


def test_container_check_passes_for_the_locked_releases(tmp_path):
    result = run_check(container_check(tmp_path))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("package", CHECKED)
def test_a_bump_in_the_lock_reaches_the_container_check(tmp_path, bumped_lock, package):
    bumped_lock(package)
    result = run_check(container_check(tmp_path))
    assert result.returncode != 0
    assert f"AssertionError: {package}" in result.stderr, result.stderr


def test_a_bump_in_the_lock_reaches_the_version_harbor_runs(bumped_lock):
    assert agent_config(
        "bedrock/converse/anthropic.claude-sonnet-4-6", "bedrock-runtime.example", 1.0
    ).kwargs["version"] == pinned_in_file(LOCK, "mini-swe-agent")
    bumped_lock("mini-swe-agent")
    assert agent_config(
        "bedrock/converse/anthropic.claude-sonnet-4-6", "bedrock-runtime.example", 1.0
    ).kwargs["version"] == BUMPED


NPM_LOCK = LOCK.parent / "claude-code-agent" / "package-lock.json"


def test_the_claude_code_version_harbor_runs_comes_from_the_npm_lock(tmp_path, monkeypatch):
    """The MCP task image installs Claude Code with npm ci from this lock, so the
    version Harbor is told to run (and checks in the container) follows it."""
    import json

    lock = json.loads(NPM_LOCK.read_text())
    locked = lock["packages"]["node_modules/@anthropic-ai/claude-code"]["version"]
    config = claude_code_agent_config(
        "bedrock/us.anthropic.claude-sonnet-4-6", "bedrock-runtime.example", 1.0)
    assert config.kwargs["version"] == locked

    lock["packages"]["node_modules/@anthropic-ai/claude-code"]["version"] = BUMPED
    bumped = tmp_path / "claude-code-agent"
    bumped.mkdir()
    (bumped / "package-lock.json").write_text(json.dumps(lock))
    monkeypatch.setattr(locked_agent, "CLAUDE_CODE_AGENT", bumped)
    config = claude_code_agent_config(
        "bedrock/us.anthropic.claude-sonnet-4-6", "bedrock-runtime.example", 1.0)
    assert config.kwargs["version"] == BUMPED


def test_the_claude_code_config_contains_the_cost_limit():
    config = claude_code_agent_config(
        "bedrock/us.anthropic.claude-sonnet-4-6", "bedrock-runtime.example", 0.75)
    assert config.kwargs["max_budget_usd"] == "0.75"
    assert config.extra_allowed_hosts == ["bedrock-runtime.example"]
