"""Output that a tool writes to standard output never reaches the MCP wire.

Harbor's console output reaches standard output while `launch_task` runs. On a
pipe that output is block-buffered, so it can be flushed after the transport
has handed the descriptor back, at process exit, and a client then reads text
that is not JSON-RPC. The test runs the real server as a plain child process
with pipes, so that its standard output stays block-buffered as in production,
with one extra tool that prints. It reads standard output to the end of the
file and requires every line to be a JSON-RPC message (MCP SDK 2.3.0,
`mcp_types.jsonrpc_message_adapter`). A client that stops reading when the
session ends cannot see a line written at shutdown; this one does.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys

from mcp_types import (
    CallToolRequestParams, CallToolResult, ClientCapabilities, Implementation,
    InitializeRequestParams, JSONRPCNotification, JSONRPCRequest, JSONRPCResponse,
    jsonrpc_message_adapter,
)
from mcp_types.version import LATEST_HANDSHAKE_VERSION
import pytest

PROJECT = Path(__file__).resolve().parents[1]
NOISY_SERVER = """
from mcp_adapter.server import build_server

server = build_server()


@server.tool()
def noisy() -> str:
    print("console output from a tool")
    return "done"


server.run()
"""
TIMEOUT_SECONDS = 120


@pytest.fixture
def anyio_backend():
    return "asyncio"


def wire(message) -> bytes:
    return (message.model_dump_json(by_alias=True, exclude_none=True) + "\n").encode()


@pytest.mark.anyio
async def test_a_tool_that_prints_leaves_the_wire_clean_through_process_exit(tmp_path):
    launcher = tmp_path / "noisy_server.py"
    launcher.write_text(NOISY_SERVER)
    environment = {**os.environ,
                   "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes/trace_testbed/task"),
                   "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
                   "RS_MCP_COST_LIMIT_USD": "1",
                   "PYTHONPATH": str(PROJECT)}
    environment.pop("PYTHONUNBUFFERED", None)
    requests = [
        JSONRPCRequest(jsonrpc="2.0", id=1, method="initialize", params=InitializeRequestParams(
            protocol_version=LATEST_HANDSHAKE_VERSION, capabilities=ClientCapabilities(),
            client_info=Implementation(name="stdout-test", version="1"),
        ).model_dump(by_alias=True, mode="json", exclude_none=True)),
        JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized"),
        JSONRPCRequest(jsonrpc="2.0", id=2, method="tools/call", params=CallToolRequestParams(
            name="noisy", arguments={}).model_dump(by_alias=True, mode="json", exclude_none=True)),
    ]

    with (tmp_path / "server.stderr").open("wb") as stderr:
        process = await asyncio.create_subprocess_exec(
            sys.executable, str(launcher), cwd=PROJECT, env=environment,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=stderr)
        process.stdin.write(b"".join(wire(message) for message in requests))
        await process.stdin.drain()

        async def read_until_the_tool_call_is_answered() -> list[bytes]:
            lines = []
            while True:
                line = await process.stdout.readline()
                assert line, "the server closed standard output before it answered the tool call"
                lines.append(line)
                message = jsonrpc_message_adapter.validate_json(line)
                if isinstance(message, JSONRPCResponse) and message.id == 2:
                    return lines

        try:
            lines = await asyncio.wait_for(read_until_the_tool_call_is_answered(), TIMEOUT_SECONDS)
            process.stdin.close()
            lines += (await asyncio.wait_for(process.stdout.read(), TIMEOUT_SECONDS)).splitlines(
                keepends=True)
            await asyncio.wait_for(process.wait(), TIMEOUT_SECONDS)
        finally:
            if process.returncode is None:
                process.kill()

    messages = [jsonrpc_message_adapter.validate_json(line) for line in lines if line.strip()]
    answer = next(message for message in messages
                  if isinstance(message, JSONRPCResponse) and message.id == 2)
    result = CallToolResult.model_validate(answer.result)
    assert not result.is_error
    assert [block.text for block in result.content] == ["done"]
    assert "console output from a tool" in (tmp_path / "server.stderr").read_text()


TOKEN_ECHO_SERVER = """\
import os, sys
sys.stderr.write("Bedrock refused the key " + os.environ["AWS_BEARER_TOKEN_BEDROCK"] + "\\n")
sys.stderr.flush()
"""


@pytest.mark.anyio
async def test_the_retained_server_stderr_holds_no_token(tmp_path, monkeypatch):
    """A server diagnostic that echoes the key keeps its line, without the key."""
    import anyio
    from mcp_adapter.recording import recorded_stdio

    sentinel = "sentinel-" * 5
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", sentinel)
    project = tmp_path / "project"
    (project / "mcp_adapter").mkdir(parents=True)
    (project / "mcp_adapter" / "__init__.py").write_text("")
    (project / "mcp_adapter" / "server.py").write_text(TOKEN_ECHO_SERVER)
    stderr_log = tmp_path / "server.stderr.log"

    async with recorded_stdio(project, tmp_path / "wire.jsonl", stderr_log, trial="stderr"):
        for _ in range(100):
            if "refused" in stderr_log.read_text():
                break
            await anyio.sleep(0.05)

    retained = stderr_log.read_text()
    assert "Bedrock refused the key" in retained
    assert sentinel not in retained
