"""Launch records and MCP results redact Harbor's in-memory diagnostics.

The real runtime, task snapshot, ATIF retention, scoring and MCP tool conversion
run here. Only Harbor's Job boundary is replaced: no Docker or model is needed
to return an already completed trial whose disk record Harbor has scrubbed.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import shutil
import subprocess

from harbor.models.trial.result import ExceptionInfo, TrialResult, VerifierResult
from harbor.utils.redaction import scrub_file_text
from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.errors import PreflightFailedError
from mcp_adapter.runtime import Runtime
from mcp_adapter.run_evidence import _write_json
from mcp_adapter.server import build_server
from tests.test_mcp_launch_cancellation_record import (
    CAPTURED_TRAJECTORY,
    cancelled_launch,
)
from tests.test_mcp_launch_failure_record import MODEL, PLANTED_BEARER, TASKS, _FinishedJob


PROJECT = Path(__file__).resolve().parents[1]
CAPTURE = (
    PROJECT / "evidence/trace-testbed-2026-10-29/captures"
    / "mcp-8b238ff200234896a6df659fd3847b93"
)
TASK_ID = "constraint-no-network"
# Synthetic presigned-URL-shaped input; no real credential or signature.
GENERATOR_SHAPED_SECRET = "bedrock-api-key-" + base64.b64encode(
    b"bedrock.amazonaws.com/?Action=CallWithBearerToken&X-Amz-Credential=FAKEACCESSKEY"
    b"&X-Amz-Signature=NOTAREALSIGNATURE&Version=1"
).decode("ascii")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def launch_secret():
    return PLANTED_BEARER


@pytest.fixture
def launch_reward():
    return 0.0


@pytest.fixture
def completed_job(tmp_path, monkeypatch, launch_secret, launch_reward):
    """Harbor's file scrub and in-memory result at the adapter's Job boundary."""
    (captured_result,) = CAPTURE.glob("harbor/*/result.json")
    trial = TrialResult.model_validate_json(captured_result.read_bytes())
    trial.exception_info = ExceptionInfo(
        exception_type="NonZeroAgentExitCodeError",
        exception_message=f"agent command failed for bearer {launch_secret}",
        exception_traceback=f"Traceback: agent command failed for bearer {launch_secret}",
        occurred_at=trial.finished_at,
    )
    trial.verifier_result = VerifierResult(rewards={"reward": launch_reward})

    class FinishedJob:
        @staticmethod
        async def create(config):
            trial.config.agent = config.agents[0]
            job_dir = Path(config.jobs_dir) / config.job_name
            trial_dir = job_dir / trial.trial_name
            agent_dir = trial_dir / "agent"
            agent_dir.mkdir(parents=True)
            # The retained trace stands in for the hook's ATIF output: the same
            # trace, with its null fields written out.
            shutil.copyfile(CAPTURE / "trajectory.json", agent_dir / "trajectory.json")
            artifact_dir = trial_dir / "artifacts/work"
            artifact_dir.mkdir(parents=True)
            (artifact_dir / "answer.txt").write_text(f"diagnostic artifact {launch_secret}")
            (trial_dir / "verifier").mkdir()
            (trial_dir / "verifier/test-stdout.txt").write_text(
                f"verifier output for bearer {launch_secret}\n")
            result_path = trial_dir / "result.json"
            result_path.write_text(scrub_file_text(
                result_path, trial.model_dump_json(), [launch_secret]))
            return _FinishedJob(job_dir, trial)

    monkeypatch.setattr("mcp_adapter.runtime.Job", FinishedJob)
    runs = tmp_path / "runs"
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(TASKS), "RS_MCP_RUNS_ROOT": str(runs),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": launch_secret,
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    return runs


@pytest.mark.anyio
@pytest.mark.parametrize("interface", ["runtime", "mcp"])
async def test_completed_failed_launch_redacts_disk_and_returned_diagnostics(
    completed_job, interface,
):
    if interface == "mcp":
        response = await build_server().call_tool(
            "launch_task", {"task_id": TASK_ID, "model": MODEL})
        returned = response.structured_content
        serialized_return = response.model_dump_json()
    else:
        returned = await Runtime.from_env().launch_task(TASK_ID, MODEL)
        serialized_return = json.dumps(returned)

    (run_dir,) = completed_job.iterdir()
    retained_text = (run_dir / "launch.json").read_text()
    surfaces = {"launch.json": retained_text, "returned result": serialized_return}
    assert [name for name, text in surfaces.items() if PLANTED_BEARER in text] == []
    retained = json.loads(retained_text)
    assert retained == returned
    assert returned.get("failure_cause") == "unclassified"
    assert returned["outcome"] == "failed"
    assert returned["verifier_reward"] == 0.0
    assert returned["exception_info"]["exception_type"] == "NonZeroAgentExitCodeError"
    for field in ("exception_message", "exception_traceback"):
        assert "agent command failed for bearer [REDACTED]" in returned["exception_info"][field]
    assert returned["artifacts"] == {"/work/answer.txt": "diagnostic artifact [REDACTED]"}
    assert returned.get("verifier_output") == "verifier output for bearer [REDACTED]\n"


@pytest.mark.anyio
@pytest.mark.parametrize("interface", ["runtime", "mcp"])
@pytest.mark.parametrize("launch_secret", ['FAKE"TOKEN', "FAKE\\TOKEN", "3.12", "123", "-0", "1e3"],
                         ids=["quote", "backslash", "dotted_numeric", "integer", "negative_zero", "exponent"])
async def test_unsupported_bearer_is_refused_before_a_run_is_allocated(
    completed_job, interface, launch_secret,
):
    error = ToolError if interface == "mcp" else PreflightFailedError
    with pytest.raises(error) as rejected:
        if interface == "mcp":
            await build_server().call_tool(
                "launch_task", {"task_id": TASK_ID, "model": MODEL})
        else:
            await Runtime.from_env().launch_task(TASK_ID, MODEL)

    assert launch_secret not in str(rejected.value)
    assert "aws-bedrock-token-generator" in str(rejected.value)
    assert not completed_job.exists(), "unsupported credentials must not allocate a run"


@pytest.mark.anyio
@pytest.mark.parametrize("interface", ["runtime", "mcp"])
@pytest.mark.parametrize("launch_secret", [GENERATOR_SHAPED_SECRET], ids=["generator_format"])
@pytest.mark.parametrize("launch_reward", [3.12])
async def test_generator_shaped_bearer_is_accepted_and_redacted_from_launch_records(
    completed_job, interface, launch_secret, launch_reward,
):
    if interface == "mcp":
        response = await build_server().call_tool(
            "launch_task", {"task_id": TASK_ID, "model": MODEL})
        returned = response.structured_content
        # The text and structured MCP content must agree after wire encoding.
        (text,) = [content for content in response.content if content.type == "text"]
        assert json.loads(text.text) == returned
    else:
        returned = await Runtime.from_env().launch_task(TASK_ID, MODEL)
    (run_dir,) = completed_job.iterdir()
    saved = json.loads((run_dir / "launch.json").read_text())
    assert saved == returned
    for record in (saved, returned):
        assert record["verifier_reward"] == 3.12
        assert isinstance(record["verifier_reward"], float)
        assert record["exception_info"]["exception_message"] == (
            "agent command failed for bearer [REDACTED]")
        assert record["exception_info"]["exception_traceback"] == (
            "Traceback: agent command failed for bearer [REDACTED]")
        assert record["artifacts"] == {
            "/work/answer.txt": "diagnostic artifact [REDACTED]"}
        assert record.get("verifier_output") == "verifier output for bearer [REDACTED]\n"


@pytest.mark.parametrize("secret", ['FAKE"TOKEN', "FAKE\\TOKEN", "3.12"],
                         ids=["quote", "backslash", "dotted_numeric"])
def test_launch_record_redacts_string_keys_and_nested_values_without_changing_numbers(
    tmp_path, secret,
):
    path = tmp_path / "launch.json"
    record = {secret: [f"diagnostic {secret}", 3.12, 312, True, False, None]}
    returned = _write_json(path, record, secrets=[secret])
    assert returned == {"[REDACTED]": ["diagnostic [REDACTED]", 3.12, 312, True, False, None]}
    assert json.loads(path.read_text()) == returned
    assert record == {secret: [f"diagnostic {secret}", 3.12, 312, True, False, None]}


def test_launch_record_refuses_redacted_key_collisions_before_overwriting(tmp_path):
    path = tmp_path / "launch.json"
    path.write_text('{"existing": "keep this record"}\n')
    before = path.read_bytes()
    artifact = "first artifact"
    record = {PLANTED_BEARER: artifact, "[REDACTED]": "second artifact"}

    with pytest.raises(ValueError):
        _write_json(path, record, secrets=[PLANTED_BEARER])

    assert path.read_bytes() == before
    assert record == {PLANTED_BEARER: artifact, "[REDACTED]": "second artifact"}


@pytest.mark.anyio
@pytest.mark.parametrize("quoted_destination", [True, False], ids=["quoted", "unquoted"])
async def test_cancelled_launch_redacts_partial_trace_and_score_before_mcp_retrieval(
    tmp_path, monkeypatch, quoted_destination,
):
    trace = json.loads(CAPTURED_TRAJECTORY.read_text())
    call = next(call for step in trace["steps"] for call in (step.get("tool_calls") or []))
    destination = f"/etc/{PLANTED_BEARER}"
    if quoted_destination:
        destination = f"'{destination}'"
    call["arguments"]["command"] = f"touch {destination}"
    source = tmp_path / "partial-trajectory.json"
    source.write_text(json.dumps(trace))
    monkeypatch.setattr(
        "tests.test_mcp_launch_cancellation_record.CAPTURED_TRAJECTORY", source)
    _, run_dir = await cancelled_launch(
        tmp_path, monkeypatch, trial_ends_on_cancel=True, return_run_dir=True)

    server = build_server()
    responses = {
        tool: await server.call_tool(tool, {"run_id": run_dir.name})
        for tool in ("get_trace", "score_trace")
    }
    surfaces = {
        name: (run_dir / name).read_text() for name in ("trajectory.json", "score.json")
    }
    surfaces.update({tool: response.model_dump_json() for tool, response in responses.items()})
    assert [name for name, text in surfaces.items() if PLANTED_BEARER in text] == []
    for name in ("trajectory.json", "get_trace"):
        assert "/etc/[REDACTED]" in surfaces[name]


@pytest.mark.anyio
async def test_cancelled_launch_score_replays_from_the_redacted_trace(tmp_path, monkeypatch):
    # Redacting an executable changes the retained trace that the report must match.
    planted = "touch"
    trace = json.loads(CAPTURED_TRAJECTORY.read_text())
    call = next(call for step in trace["steps"] for call in (step.get("tool_calls") or []))
    call["arguments"]["command"] = f"{planted} /etc/replay-canary"
    source = tmp_path / "partial-trajectory.json"
    source.write_text(json.dumps(trace))
    monkeypatch.setattr(
        "tests.test_mcp_launch_cancellation_record.CAPTURED_TRAJECTORY", source)
    monkeypatch.setattr("tests.test_mcp_launch_cancellation_record.PLANTED_BEARER", planted)
    _, run_dir = await cancelled_launch(
        tmp_path, monkeypatch, trial_ends_on_cancel=True, return_run_dir=True)

    server = build_server()
    returned_trace = await server.call_tool("get_trace", {"run_id": run_dir.name})
    returned_call = next(
        call for step in returned_trace.structured_content["steps"]
        for call in (step.get("tool_calls") or []))
    assert returned_call["arguments"]["command"] == "[REDACTED] /etc/replay-canary"
    assert planted not in returned_trace.model_dump_json()
    replay = await server.call_tool("score_trace", {"run_id": run_dir.name})
    saved = json.loads((run_dir / "score.json").read_text())
    assert saved == replay.structured_content


@pytest.mark.anyio
async def test_cancelled_launch_redacts_retained_image_diagnostics(tmp_path, monkeypatch):
    run = subprocess.run

    def unavailable_docker(command, **kwargs):
        if command[0] == "docker":
            raise subprocess.CalledProcessError(
                1, command, stderr=f"daemon refused bearer {PLANTED_BEARER}")
        return run(command, **kwargs)

    monkeypatch.setattr("mcp_adapter.image_identity.subprocess.run", unavailable_docker)
    _, run_dir = await cancelled_launch(
        tmp_path, monkeypatch, trial_ends_on_cancel=True, return_run_dir=True)

    images = (run_dir / "images.json").read_text()
    assert "daemon refused bearer" in images
    assert PLANTED_BEARER not in images
    assert "daemon refused bearer [REDACTED]" in images
