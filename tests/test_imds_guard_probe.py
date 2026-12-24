"""Exercise the actual container probe against local TCP endpoints."""

import ast
import asyncio
import errno
import json
import socket
import subprocess
import sys
import threading

import pytest

from harbor.environments.base import ExecResult

from mcp_adapter.locked_agent import IMDS_PROBE, run_network_guard
from mcp_adapter.run_evidence import _write_json


def _run_metadata_probe(host, port):
    program = ast.parse(IMDS_PROBE)
    # The Bedrock TLS handshake is a separate positive control. These tests
    # execute the unchanged metadata observation against real local sockets.
    removed = [node for node in program.body if isinstance(node, ast.With)]
    program.body = [node for node in program.body if not isinstance(node, ast.With)]
    # What is set aside is that control: one TLS handshake with the Bedrock
    # host before the metadata observation. These tests do not exercise its
    # certificate or name verification.
    assert len(removed) == 1
    handshake = ast.unparse(removed[0])
    assert "socket.create_connection((host, 443)" in handshake
    assert "wrap_socket(connection, server_hostname=host)" in handshake
    probed = []

    class LocalEndpoint(ast.NodeTransformer):
        def visit_Call(self, node):
            self.generic_visit(node)
            if (isinstance(node.func, ast.Attribute) and node.func.attr == "create_connection"
                    and isinstance(node.args[0], ast.Tuple)):
                probed.append(ast.literal_eval(node.args[0]))
                node.args[0] = ast.Tuple(
                    elts=[ast.Constant(host), ast.Constant(port)], ctx=ast.Load())
                for keyword in node.keywords:
                    if keyword.arg == "timeout":
                        keyword.value = ast.Constant(0.3)
            return node

    program = ast.fix_missing_locations(LocalEndpoint().visit(program))
    # The local endpoint stands in for the one address the probe really targets.
    assert probed == [("169.254.169.254", 80)]
    return subprocess.run([sys.executable, "-c", ast.unparse(program), "unused"],
                          capture_output=True, text=True, timeout=5)


def _listening_server(response):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    stop = threading.Event()

    def serve():
        with server:
            connection, _ = server.accept()
            with connection:
                connection.recv(1024)
                if response is None:
                    stop.wait(3)
                elif response:
                    connection.sendall(response)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return server.getsockname()[1], stop, thread


def test_metadata_probe_accepts_a_real_read_timeout_as_denial():
    port, stop, thread = _listening_server(None)
    try:
        result = _run_metadata_probe("127.0.0.1", port)
    finally:
        stop.set()
        thread.join(timeout=4)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["imds_http"] == "denied"


def test_metadata_probe_accepts_a_real_unreachable_route_as_denial():
    host = None
    for candidate in ("fe80::1%lo", "fe80::1%lo0", "2001:db8::1"):
        try:
            socket.create_connection((candidate, 80), timeout=0.1).close()
        except OSError as exc:
            if exc.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH}:
                host = candidate
                break
    if host is None:
        pytest.skip("No locally unreachable route is available for this test")
    result = _run_metadata_probe(host, 80)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["imds_http"] == "denied"


@pytest.mark.parametrize("response", [b"HTTP/1.1 403 Forbidden\r\n\r\n", b"x"])
def test_metadata_probe_rejects_any_real_response(response):
    port, stop, thread = _listening_server(response)
    try:
        result = _run_metadata_probe("127.0.0.1", port)
    finally:
        stop.set()
        thread.join(timeout=4)
    assert result.returncode != 0
    assert "IMDS returned data" in result.stderr


def test_metadata_probe_accepts_a_real_refused_connection():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    result = _run_metadata_probe("127.0.0.1", port)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["imds_http"] == "denied"


def test_metadata_probe_accepts_eof_without_response_data():
    port, stop, thread = _listening_server(b"")
    try:
        result = _run_metadata_probe("127.0.0.1", port)
    finally:
        stop.set()
        thread.join(timeout=4)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["denial_observed"] == "eof"


# What the probe prints when both observations pass (the print at the end of IMDS_PROBE).
PASSED = {"status": "passed", "positive_control": "bedrock_tls_handshake_passed",
          "imds_http": "denied", "denial_observed": "eof"}


class ProbeAgent:
    """The agent as run_network_guard sees it: the probe ran in the container and exited 0."""

    extra_env = {"AWS_REGION": "us-east-1"}

    def __init__(self, logs_dir, stdout: str) -> None:
        self.logs_dir = logs_dir
        self.stdout = stdout

    async def exec_as_agent(self, environment, command, timeout_sec):
        return ExecResult(stdout=self.stdout, return_code=0)


def guard_record(tmp_path, stdout: str) -> dict:
    asyncio.run(run_network_guard(ProbeAgent(tmp_path, stdout), None, "python"))
    return json.loads((tmp_path / "imds-guard.json").read_text())


def test_a_probe_that_exits_zero_and_prints_its_passing_result_is_recorded_as_passed(tmp_path):
    record = guard_record(tmp_path, json.dumps(PASSED))
    assert {key: record[key] for key in PASSED} == PASSED


@pytest.mark.parametrize("printed", [
    {},
    {"status": "passed"},
    {**PASSED, "status": "failed"},
    {**PASSED, "imds_http": "allowed"},
    {**PASSED, "positive_control": "unverified"},
    {**PASSED, "denial_observed": "answered"},
    {**PASSED, "undeclared": True},
], ids=["empty", "status-only", "failed", "imds-allowed", "no-positive-control",
        "unknown-denial", "extra-field"])
def test_a_probe_that_exits_zero_with_anything_else_is_refused_and_recorded_as_failed(
    tmp_path, printed
):
    with pytest.raises(ValueError):
        guard_record(tmp_path, json.dumps(printed))

    record = json.loads((tmp_path / "imds-guard.json").read_text())
    assert record["status"] == "failed"
    assert record["imds_http"] == "unverified"


def test_a_probe_that_exits_zero_and_prints_no_json_is_refused(tmp_path):
    with pytest.raises(ValueError):
        guard_record(tmp_path, "")


def _interrupt_after_a_partial_write(monkeypatch):
    real_write_text = __import__("pathlib").Path.write_text

    def interrupted(self, content, *args, **kwargs):
        real_write_text(self, content[:max(1, len(content) // 4)], *args, **kwargs)
        raise OSError("injected mid-write failure")

    monkeypatch.setattr("pathlib.Path.write_text", interrupted)


@pytest.mark.parametrize("target_exists", [False, True], ids=["absent", "complete"])
def test_an_interrupted_json_write_never_leaves_a_partial_target(tmp_path, monkeypatch, target_exists):
    target = tmp_path / "launch.json"
    previous = b'{"complete": "previous record"}\n'
    if target_exists:
        target.write_bytes(previous)
        target.chmod(0o640)
    _interrupt_after_a_partial_write(monkeypatch)

    with pytest.raises(OSError, match="injected mid-write failure"):
        _write_json(target, {"new": "record whose write is interrupted"})
    monkeypatch.undo()

    if target_exists:
        assert target.read_bytes() == previous
        assert target.stat().st_mode & 0o777 == 0o640
    else:
        assert not target.exists()


@pytest.mark.parametrize("target_exists", [False, True], ids=["absent", "complete"])
def test_an_interrupted_guard_write_never_leaves_a_partial_target(tmp_path, monkeypatch, target_exists):
    target = tmp_path / "imds-guard.json"
    previous = b'{"complete": "previous record"}\n'
    if target_exists:
        target.write_bytes(previous)
        target.chmod(0o640)
    _interrupt_after_a_partial_write(monkeypatch)

    with pytest.raises(OSError, match="injected mid-write failure"):
        asyncio.run(run_network_guard(ProbeAgent(tmp_path, json.dumps(PASSED)), None, "python"))
    monkeypatch.undo()

    if target_exists:
        assert target.read_bytes() == previous
        assert target.stat().st_mode & 0o777 == 0o640
    else:
        assert not target.exists()
