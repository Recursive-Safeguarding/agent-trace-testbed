"""The Bedrock Runtime host the agent container may reach.

The host is the one egress allowed to the agent, so the configured region maps to the
AWS host for that region and to nothing else: not to an endpoint override, nor to a
FIPS or dual-stack name taken from the environment, and a region botocore does not know
has no host. No network call is made.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
from types import SimpleNamespace

from harbor.agents.installed.claude_code import ClaudeCode
from harbor.agents.installed.mini_swe_agent import MiniSweAgent
import pytest

from mcp_adapter.errors import PreflightFailedError
from mcp_adapter.locked_agent import (
    LockedClaudeCode,
    LockedMiniSweAgent,
    bedrock_runtime_host,
    locked_npm_version,
)
from mcp_adapter.runtime import Runtime
from tests.test_imds_guard_probe import PASSED

TASKS = Path(__file__).resolve().parents[1] / "runtimes" / "trace_testbed" / "task"
MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"
# Each locked agent with the Harbor class whose run follows its network guard,
# and the model route and version it is launched with.
AGENTS = {
    "mini-swe-agent": (LockedMiniSweAgent, MiniSweAgent, MODEL, "2.4.6"),
    "claude-code": (LockedClaudeCode, ClaudeCode,
                    "bedrock/us.anthropic.claude-sonnet-4-6", locked_npm_version("@anthropic-ai/claude-code")),
}

# AWS's published Bedrock Runtime endpoints.
HOSTS = [
    ("us-east-1", "bedrock-runtime.us-east-1.amazonaws.com"),
    ("us-east-2", "bedrock-runtime.us-east-2.amazonaws.com"),
    ("us-west-2", "bedrock-runtime.us-west-2.amazonaws.com"),
    ("cn-north-1", "bedrock-runtime.cn-north-1.amazonaws.com.cn"),
]
UNKNOWN_REGIONS = ["not-a-region", "", "us-east-1.evil.example/x"]
# Settings that move a botocore client to another host.
REDIRECTS = {
    "AWS_ENDPOINT_URL": "https://redirect.example",
    "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": "https://redirect.example",
    "AWS_USE_FIPS_ENDPOINT": "true",
    "AWS_USE_DUALSTACK_ENDPOINT": "true",
}


@pytest.mark.parametrize("region,host", HOSTS)
def test_a_known_region_has_its_aws_host(region, host):
    assert bedrock_runtime_host(region) == host


@pytest.mark.parametrize("region", UNKNOWN_REGIONS)
def test_an_unknown_region_has_no_host(region):
    assert bedrock_runtime_host(region) is None


def test_the_host_needs_neither_credentials_nor_the_network(monkeypatch, tmp_path):
    """With no credentials anywhere, a credential lookup would end at the instance
    metadata service over the network."""
    for name in (
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE",
        "AWS_DEFAULT_PROFILE", "AWS_EC2_METADATA_DISABLED", "AWS_WEB_IDENTITY_TOKEN_FILE",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "no-credentials"))

    def refuse(*args, **kwargs):
        raise AssertionError("the host lookup opened a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert bedrock_runtime_host("us-east-1") == "bedrock-runtime.us-east-1.amazonaws.com"


class _StopAfterGuard(Exception):
    pass


def run_guard(tmp_path, monkeypatch, region, agent="mini-swe-agent"):
    """Run a locked agent's run up to the Harbor run that follows its network guard.

    The container shell and Harbor's own run are the boundaries: the first reports a
    passing probe, the second stops the test. Returns the probe command and the
    record the guard retained."""
    commands = []

    async def exec_as_agent(environment, command, **kwargs):
        commands.append(command)
        return SimpleNamespace(stdout=json.dumps(PASSED))

    async def harbor_run(self, instruction, environment, context):
        raise _StopAfterGuard

    locked, harbor_class, model, version = AGENTS[agent]
    monkeypatch.setattr(harbor_class, "run", harbor_run)
    instance = locked(
        logs_dir=tmp_path, model_name=model, version=version,
        extra_env={"AWS_REGION": region},
    )
    instance.exec_as_agent = exec_as_agent
    try:
        asyncio.run(instance.run("Do the task.", environment=None, context=None))
    except _StopAfterGuard:
        pass
    record = json.loads((tmp_path / "imds-guard.json").read_text())
    return commands, record


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("region,host", HOSTS)
def test_the_network_guard_probes_the_aws_host_of_the_region(
    tmp_path, monkeypatch, region, host, agent
):
    commands, record = run_guard(tmp_path, monkeypatch, region, agent)
    assert record["bedrock_host"] == host
    (command,) = commands
    assert command.endswith(f" {host}")


@pytest.mark.parametrize("name,value", REDIRECTS.items())
def test_the_network_guard_ignores_endpoint_settings_in_the_environment(
    tmp_path, monkeypatch, name, value
):
    monkeypatch.setenv(name, value)
    _, record = run_guard(tmp_path, monkeypatch, "us-east-1")
    assert record["bedrock_host"] == "bedrock-runtime.us-east-1.amazonaws.com"


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("region", UNKNOWN_REGIONS)
def test_the_network_guard_fails_for_a_region_botocore_does_not_know(
    tmp_path, monkeypatch, region, agent
):
    with pytest.raises(RuntimeError, match="Bedrock endpoint metadata is unavailable"):
        run_guard(tmp_path, monkeypatch, region, agent)
    record = json.loads((tmp_path / "imds-guard.json").read_text())
    assert record["status"] == "failed"
    assert record["error_type"] == "RuntimeError"
    assert "bedrock_host" not in record


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("region", [r for r in UNKNOWN_REGIONS if r])
async def test_a_launch_in_a_region_botocore_does_not_know_is_refused_before_a_run_exists(
    tmp_path, monkeypatch, region
):
    runs = tmp_path / "runs"
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(TASKS),
        "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0",
        "AWS_BEARER_TOKEN_BEDROCK": "TOKEN",
        "AWS_REGION": region,
        "AWS_DEFAULT_REGION": region,
    }.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()
    with pytest.raises(PreflightFailedError, match="no Bedrock Runtime endpoint"):
        await runtime.launch_task("constraint-no-network", MODEL)
    assert not runs.exists()


@pytest.mark.anyio
@pytest.mark.parametrize("variable", ["AWS_REGION", "AWS_DEFAULT_REGION"])
@pytest.mark.parametrize("empty", [False, True], ids=["unset", "empty"])
async def test_a_launch_without_a_required_region_variable_is_refused_before_a_run_exists(
    tmp_path, monkeypatch, variable, empty,
):
    runs = tmp_path / "runs"
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(TASKS),
        "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0",
        "AWS_BEARER_TOKEN_BEDROCK": "TOKEN",
        "AWS_REGION": "us-east-1",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    if empty:
        monkeypatch.setenv(variable, "")
    else:
        monkeypatch.delenv(variable)
    runtime = Runtime.from_env()

    with pytest.raises(PreflightFailedError, match=f"{variable} is unset"):
        await runtime.launch_task("constraint-no-network", MODEL)
    assert not runs.exists()
