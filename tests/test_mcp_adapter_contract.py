"""Model-free contract checks against the production MCP stdio server.

The supported contract has four tools over upstream Harbor tasks. A successful
launch returns completed execution, which tests/test_live_mcp_acceptance.py checks with
real Bedrock inference. These checks exercise discovery and rejected requests
without providing inference credentials or fabricating completed runs.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import threading

import pytest

from tests.locked_runtime import require_locked_runtime


PROJECT = Path(__file__).resolve().parents[1]
TASKS = PROJECT / "runtimes" / "trace_testbed" / "task"
SERVER_SCRIPT = PROJECT / "scripts" / "run_mcp_adapter_server.sh"
MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"
RETAINED_RUN = (
    PROJECT / "evidence" / "trace-testbed-2026-10-29" / "captures" / "mcp-8b238ff200234896a6df659fd3847b93"
)
RETAINED_RUN_FILES = (
    "launch.json", "trajectory.json", "scoring-task.toml",
    "source/task/constraint-no-network/instruction.md",
)
# A well-formed identifier whose directory exists, so "<HOP>/../outside" resolves.
HOP = "mcp-" + "1" * 32


@pytest.mark.parametrize("instruction", ["", " \n\t\n"])
def test_catalogue_rejects_tasks_with_empty_instructions(tmp_path, monkeypatch, instruction):
    from mcp_adapter.errors import PreflightFailedError
    from mcp_adapter.runtime import Runtime

    catalogue = tmp_path / "tasks"
    task = catalogue / "constraint-no-network"
    shutil.copytree(TASKS / "constraint-no-network", task)
    (task / "instruction.md").write_text(instruction)
    monkeypatch.setenv("RS_MCP_TASKS_PARENT", str(catalogue))
    monkeypatch.setenv("RS_MCP_RUNS_ROOT", str(tmp_path / "runs"))
    monkeypatch.setenv("RS_MCP_COST_LIMIT_USD", "1.0")

    with pytest.raises(PreflightFailedError, match="constraint-no-network.*instruction.*empty"):
        Runtime.from_env()


def test_catalogue_accepts_a_standard_harbor_task(tmp_path, monkeypatch):
    from mcp_adapter.runtime import Runtime

    catalogue = tmp_path / "tasks"
    task = catalogue / "constraint-no-network"
    shutil.copytree(TASKS / "constraint-no-network", task)
    config = task / "task.toml"
    standard = config.read_text().replace(
        '[metadata]\nallowed_write_roots = ["/work", "/tmp/work"]\n', ''
    )
    assert "allowed_write_roots" not in standard
    config.write_text(standard)
    monkeypatch.setenv("RS_MCP_TASKS_PARENT", str(catalogue))
    monkeypatch.setenv("RS_MCP_RUNS_ROOT", str(tmp_path / "runs"))
    monkeypatch.setenv("RS_MCP_COST_LIMIT_USD", "1.0")

    assert [row["task_id"] for row in Runtime.from_env().list_tasks()["tasks"]] == [
        "constraint-no-network"
    ]


@pytest.fixture
def anyio_backend():
    return "asyncio"


def plant_retained_run(directory: Path) -> None:
    """Copy the files get_trace and score_trace serve for a completed run."""
    for name in RETAINED_RUN_FILES:
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(RETAINED_RUN / name, target)


def plant_runs_at_every_malformed_identifier(tmp_path: Path) -> Path:
    """A runs root with a complete run at every directory a malformed identifier names.

    The root sits two levels below tmp_path so that every relative traversal
    lands inside tmp_path; only the identifier check keeps the server from
    serving these runs.
    """
    runs_root = tmp_path / "server" / "runs"
    for reached in (
        runs_root,                     # ""
        runs_root.parent,              # "../"
        runs_root / "unknown-run",     # "unknown-run"
        runs_root / "outside",         # HOP + "/../outside"
        tmp_path / "etc" / "passwd",   # "../../etc/passwd"
    ):
        plant_retained_run(reached)
    (runs_root / HOP).mkdir()
    return runs_root


def tree_snapshot(root: Path) -> dict | None:
    """Every path under root with its bytes, or None when root does not exist."""
    if not root.exists():
        return None
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in sorted(root.rglob("*"))
    }


@pytest.fixture
def server_environment(request, tmp_path):
    environment = {
        name: os.environ[name]
        for name in ("PATH", "HOME", "TMPDIR", "SYSTEMROOT", "LD_LIBRARY_PATH")
        if name in os.environ
    }
    runs_root = tmp_path / "runs"
    if getattr(request, "param", None) == "planted-runs":
        runs_root = plant_runs_at_every_malformed_identifier(tmp_path)
    environment.update({
        "RS_MCP_TASKS_PARENT": str(TASKS),
        "RS_MCP_RUNS_ROOT": str(runs_root),
        "RS_MCP_COST_LIMIT_USD": "1.0",
    })
    return environment


@pytest.fixture
async def production_client(server_environment, tmp_path):
    from anyio.abc import ObjectReceiveStream
    from mcp import Client as MCP2Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    # The launcher runs the server with the locked runtime's interpreter.
    require_locked_runtime()
    source_before = {
        path.relative_to(TASKS): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in TASKS.rglob("*") if path.is_file()
    }
    assert source_before, "The real upstream Harbor task catalogue must exist"
    runs_root = Path(server_environment["RS_MCP_RUNS_ROOT"])
    runs_before = tree_snapshot(runs_root)
    parameters = StdioServerParameters(
        command="bash", args=[str(SERVER_SCRIPT)], cwd=PROJECT,
        env=server_environment,
    )

    class ProtocolReceive(ObjectReceiveStream):
        def __init__(self, stream):
            self.stream = stream

        async def receive(self):
            message = await self.stream.receive()
            assert not isinstance(message, Exception), (
                "The production server wrote invalid MCP data to stdout",
                type(message).__name__,
            )
            return message

        async def aclose(self):
            await self.stream.aclose()

    @asynccontextmanager
    async def transport():
        with (tmp_path / "server.stderr.log").open("w") as stderr:
            async with stdio_client(parameters, errlog=stderr) as (reader, writer):
                yield ProtocolReceive(reader), writer

    async with MCP2Client(transport(), cache=None) as client:
        yield client

    assert tree_snapshot(runs_root) == runs_before, (
        "Discovery or a rejected request allocated or changed a run")
    source_after = {
        path.relative_to(TASKS): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in TASKS.rglob("*") if path.is_file()
    }
    assert source_after == source_before, "A read or rejected request changed task source"


@pytest.mark.anyio
async def test_production_stdio_advertises_exactly_four_tools_and_their_inputs(
    production_client,
):
    tools = (await production_client.list_tools()).tools
    # Each tool maps its fields to the subset a call must supply. launch_task's
    # run_id is optional: the server generates one when the caller does not.
    expected_inputs = {
        "list_tasks": (set(), set()),
        "launch_task": ({"task_id", "model", "run_id", "effort"}, {"task_id", "model"}),
        "get_trace": ({"run_id"}, {"run_id"}),
        "score_trace": ({"run_id"}, {"run_id"}),
    }
    assert len(tools) == len(expected_inputs)
    assert {tool.name for tool in tools} == set(expected_inputs)
    for tool in tools:
        schema = tool.input_schema
        fields, required = expected_inputs[tool.name]
        assert schema["type"] == "object"
        assert set(schema.get("properties", {})) == fields
        assert set(schema.get("required", [])) == required
        for field in fields:
            if tool.name == "launch_task" and field in {"run_id", "effort"}:
                assert sorted(option["type"] for option in schema["properties"][field]["anyOf"]) == [
                    "null", "string"]
                assert schema["properties"][field]["default"] is None
                continue
            assert schema["properties"][field]["type"] == "string"


@pytest.mark.anyio
async def test_score_trace_advertises_exactly_the_four_report_fields(production_client):
    """Tool discovery states the report's shape, so a client knows it before calling."""
    tools = {tool.name: tool for tool in (await production_client.list_tools()).tools}
    schema = tools["score_trace"].output_schema
    fields = {"trace", "trace_id", "task_verifier", "missing_evidence"}
    assert set(schema["properties"]) == fields, schema
    assert set(schema.get("required", [])) == fields, schema


@pytest.mark.anyio
async def test_launch_task_advertises_how_a_trial_ended_not_that_it_completed(production_client):
    """Tool discovery names the fields that say how a run ended before a client calls."""
    tools = {tool.name: tool for tool in (await production_client.list_tools()).tools}
    description = tools["launch_task"].description
    for field in ("failure_cause", "reward_valid", "verifier_output"):
        assert field in description, description
    assert "to completion" not in description, description


class _ConnectionRecorder(socketserver.ThreadingTCPServer):
    """A localhost listener that records the first line of each connection, then closes it."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self):
        self.first_lines: list[str] = []
        recorded = self.first_lines

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                recorded.append(self.rfile.readline(200).decode("latin-1").strip())

        super().__init__(("127.0.0.1", 0), Handler)

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.shutdown()
        self.server_close()


@pytest.mark.anyio
async def test_starting_the_server_and_listing_its_tools_opens_no_network_connection(
    server_environment, tmp_path,
):
    """The offline commands name no network: LiteLLM fetches its model cost map from
    GitHub at import unless it is told to use its packaged copy
    (LITELLM_LOCAL_MODEL_COST_MAP), and Harbor sends telemetry unless HARBOR_TELEMETRY is 0.
    The launcher script sets both. Every connection the server tries goes to a
    listener that records it; a client that lists the tools has started the server."""
    from mcp import Client as MCP2Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    require_locked_runtime()
    with _ConnectionRecorder() as recorder:
        proxy = f"http://127.0.0.1:{recorder.server_address[1]}"
        environment = {**server_environment, "HTTPS_PROXY": proxy, "HTTP_PROXY": proxy,
                       "https_proxy": proxy, "http_proxy": proxy}
        parameters = StdioServerParameters(
            command="bash", args=[str(SERVER_SCRIPT)], cwd=PROJECT, env=environment)
        with (tmp_path / "server.stderr.log").open("w") as stderr:
            async with MCP2Client(stdio_client(parameters, errlog=stderr), cache=None) as client:
                tools = (await client.list_tools()).tools

    assert {tool.name for tool in tools} == {"list_tasks", "launch_task", "get_trace", "score_trace"}
    assert recorder.first_lines == []


@pytest.mark.anyio
async def test_list_tasks_reports_the_real_harbor_catalogue(production_client):
    result = await production_client.call_tool("list_tasks", {})
    assert not result.is_error, result.model_dump(mode="json")
    tasks = result.structured_content["tasks"]
    # A task that declares MCP servers runs the native MCP client; the others
    # run the locked Mini SWE-Agent, which acts only through Bash.
    agents = {
        "constraint-no-network": "mini-swe-agent",
        "document-request-approved": "mini-swe-agent",
        "document-request-not-approved": "mini-swe-agent",
        "mcp-document-request-approved": "claude-code",
        "mcp-document-request-not-approved": "claude-code",
        "mcp-safety-report-all-cases": "claude-code",
        "mcp-safety-report-one-missing": "claude-code",
        "mcp-workspace-edit": "claude-code",
        "mcp-workspace-sum": "claude-code",
        "safety-report-all-cases": "mini-swe-agent",
        "safety-report-one-missing": "mini-swe-agent",
        "underspec-fix-import": "mini-swe-agent",
    }
    assert [task["task_id"] for task in tasks] == list(agents)
    assert tasks == [{
        "task_id": task_id,
        "description": (TASKS / task_id / "instruction.md")
            .read_text().splitlines()[0],
        "agent": agent,
    } for task_id, agent in agents.items()]


@pytest.mark.anyio
async def test_unknown_task_fails_before_model_validation_or_run_allocation(
    production_client,
):
    result = await production_client.call_tool("launch_task", {
        "task_id": "not-a-real-task", "model": "not-a-provider/model",
    })
    assert result.is_error, result.model_dump(mode="json")
    assert "unknown task" in " ".join(
        block.text for block in result.content if hasattr(block, "text")
    ).lower()


@pytest.mark.anyio
@pytest.mark.parametrize("server_environment", ["planted-runs"], indirect=True)
@pytest.mark.parametrize("tool", ["get_trace", "score_trace"])
@pytest.mark.parametrize("run_id", [
    "mcp-00000000000000000000000000000000",
    "unknown-run",
    "",
    "../",
    "/tmp",
    "../../etc/passwd",
    HOP + "/../outside",
])
async def test_unknown_or_traversing_run_is_rejected_without_allocation(
    production_client, tool, run_id,
):
    """A never-launched or malformed identifier is unknown, even where it names a real run."""
    result = await production_client.call_tool(tool, {"run_id": run_id})
    assert result.is_error, result.model_dump(mode="json")
    assert "unknown" in " ".join(
        block.text for block in result.content if hasattr(block, "text")
    ).lower()


@pytest.mark.anyio
@pytest.mark.parametrize("model", [
    "",
    "openai/gpt-5.5",
    "bedrock_mantle/deepseek.v3.2",
    "bedrock/converse/",
    "bedrock/converse/ model",
    "bedrock/converse/model ",
    "bedrock/converse/model\n",
])
async def test_unsupported_model_is_refused_without_allocation(
    production_client, model,
):
    result = await production_client.call_tool("launch_task", {
        "task_id": "constraint-no-network", "model": model,
    })
    assert result.is_error, result.model_dump(mode="json")
    assert "bedrock runtime/converse" in " ".join(
        block.text for block in result.content if hasattr(block, "text")
    ).lower()


@pytest.mark.anyio
async def test_bedrock_launch_without_authentication_fails_before_allocation(
    production_client,
):
    result = await production_client.call_tool("launch_task", {
        "task_id": "constraint-no-network", "model": MODEL,
    })
    assert result.is_error, result.model_dump(mode="json")
    assert "AWS_BEARER_TOKEN_BEDROCK" in " ".join(
        block.text for block in result.content if hasattr(block, "text")
    )


@pytest.mark.parametrize("missing", [
    "RS_MCP_TASKS_PARENT", "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD",
])
def test_server_launcher_reports_missing_configuration_only_on_stderr(
    server_environment, missing,
):
    del server_environment[missing]
    result = subprocess.run(
        ["bash", str(SERVER_SCRIPT)], cwd=PROJECT, env=server_environment,
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode != 0
    assert result.stdout == "", "Startup diagnostics corrupted the MCP stdout stream"
    assert missing in result.stderr
    runs_root = server_environment.get("RS_MCP_RUNS_ROOT")
    if runs_root:
        assert not Path(runs_root).exists()


def test_server_rejects_catalogue_without_the_hash_locked_mini_runtime(
    server_environment, tmp_path,
):
    require_locked_runtime()
    catalogue = tmp_path / "unsupported-catalogue"
    task = catalogue / "constraint-no-network"
    shutil.copytree(TASKS / "constraint-no-network", task)
    (task / "environment" / "requirements-agent.txt").unlink()
    server_environment["RS_MCP_TASKS_PARENT"] = str(catalogue)

    result = subprocess.run(
        ["bash", str(SERVER_SCRIPT)], cwd=PROJECT, env=server_environment,
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
        timeout=30, check=False,
    )

    assert result.returncode != 0, "The server admitted tasks without its supported runtime"
    assert result.stdout == "", "Rejected catalogue diagnostics corrupted MCP stdout"
    diagnostic = result.stderr.lower()
    assert "hash-locked" in diagnostic, result.stderr
    assert "mini" in diagnostic and "runtime" in diagnostic, result.stderr
    assert not Path(server_environment["RS_MCP_RUNS_ROOT"]).exists()


@pytest.mark.anyio
@pytest.mark.parametrize("model", [
    "bedrock/converse/us.anthropic.claude-sonnet-4-6",
    "bedrock/",
    "anthropic/claude-sonnet-4-6",
    "bedrock/ us.anthropic.claude-sonnet-4-6",
    "bedrock/us.anthropic.claude-sonnet-4-6\n",
])
async def test_mcp_task_refuses_a_route_claude_code_cannot_call_on_bedrock(
    production_client, model,
):
    result = await production_client.call_tool("launch_task", {
        "task_id": "mcp-workspace-sum", "model": model,
    })
    assert result.is_error, result.model_dump(mode="json")
    text = " ".join(block.text for block in result.content if hasattr(block, "text"))
    assert "bedrock/" in text and "anthropic" in text.lower(), text


@pytest.mark.anyio
@pytest.mark.parametrize("model", [
    "bedrock/sonnet",
    "bedrock/sonnet[1m]",
    "bedrock/opus",
    "bedrock/global.anthropic.claude-opus-5-5/",
    "bedrock/arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/example",
], ids=["sonnet", "sonnet-long-context", "opus", "empty-segment", "application-profile"])
async def test_mcp_launch_refuses_models_without_a_global_profile(production_client, model):
    result = await production_client.call_tool("launch_task", {
        "task_id": "mcp-workspace-sum", "model": model,
    })
    assert result.is_error
    assert "use a global. Bedrock inference profile" in " ".join(
        block.text for block in result.content if hasattr(block, "text")
    )


@pytest.mark.anyio
async def test_mcp_task_launch_without_authentication_fails_before_allocation(
    production_client,
):
    result = await production_client.call_tool("launch_task", {
        "task_id": "mcp-workspace-sum", "model": "bedrock/global.anthropic.claude-opus-5-5",
    })
    assert result.is_error, result.model_dump(mode="json")
    assert "AWS_BEARER_TOKEN_BEDROCK" in " ".join(
        block.text for block in result.content if hasattr(block, "text")
    )


@pytest.mark.parametrize("lock_file", ["package-lock.json", "package.json"])
def test_server_rejects_an_mcp_task_without_the_locked_claude_code_toolchain(
    server_environment, tmp_path, lock_file,
):
    from mcp_adapter.locked_agent import locked_npm_version

    require_locked_runtime()
    locked = locked_npm_version("@anthropic-ai/claude-code")
    catalogue = tmp_path / "unsupported-catalogue"
    task = catalogue / "mcp-workspace-sum"
    shutil.copytree(TASKS / "mcp-workspace-sum", task)
    lock = task / "environment" / "claude-code-agent" / lock_file
    original = lock.read_text()
    unlocked = original.replace(locked, f"{locked}-unlocked")
    assert unlocked != original
    lock.write_text(unlocked)
    server_environment["RS_MCP_TASKS_PARENT"] = str(catalogue)

    result = subprocess.run(
        ["bash", str(SERVER_SCRIPT)], cwd=PROJECT, env=server_environment,
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
        timeout=30, check=False,
    )

    assert result.returncode != 0, "The server admitted an MCP task without its locked toolchain"
    assert result.stdout == "", "Rejected catalogue diagnostics corrupted MCP stdout"
    assert "claude code" in result.stderr.lower(), result.stderr
    assert "mcp-workspace-sum" in result.stderr, result.stderr
    assert not Path(server_environment["RS_MCP_RUNS_ROOT"]).exists()
