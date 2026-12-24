"""The host never follows a link that a task container can plant.

A task container writes into directories that Harbor mounts from the host: the
agent logs and the artifacts. After the container stops, the host converts the
agent's native record, retains the trace and reads the artifacts from those
directories. A symbolic link at any of those names would make a host read or
write land on a host file outside the trial, so each case here plants one and
checks that the host file keeps its bytes and the retained evidence is what the
container really wrote.

The hardlink cases are the replay command's: an output path that names the same
file as an input or the interpreter must not write through it.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

from harbor.models.agent.context import AgentContext
from harbor.models.trajectories import Trajectory
from harbor.models.trial.paths import TrialPaths
from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.locked_agent import LockedClaudeCode, LockedMiniSweAgent, convert_in_host_staging
from mcp_adapter.run_evidence import _retain_trace
from mcp_adapter.runtime import Runtime
from tests.test_mcp_launch_failure_record import MODEL
from tests.test_mcp_launch_redaction import (  # noqa: F401  (fixtures)
    anyio_backend,
    completed_job,
    launch_reward,
    launch_secret,
)

PROJECT = Path(__file__).resolve().parents[1]
TASKS = PROJECT / "runtimes" / "trace_testbed" / "task"
EVIDENCE = PROJECT / "evidence/trace-testbed-2026-10-29"
CAPTURE = EVIDENCE / "captures/mcp-8b238ff200234896a6df659fd3847b93"
(NATIVE_MINI,) = CAPTURE.glob("harbor/*/agent/mini-swe-agent.trajectory.json")
CLAUDE_SESSION = PROJECT / "tests/data/claude-code-mcp-trial/session.jsonl"
INTERPRETER = EVIDENCE / "replay/reference-interpreter"
HOST_TEXT = "a host file that no trial may touch\n"
RUN_ID = "mcp-" + "a" * 32


def host_file(directory: Path) -> Path:
    """A file outside every trial, standing for a host file a link could name."""
    path = directory / "outside" / "host-file.txt"
    path.parent.mkdir()
    path.write_text(HOST_TEXT)
    return path


def mini_logs(directory: Path) -> tuple[Path, LockedMiniSweAgent]:
    native = json.loads(NATIVE_MINI.read_bytes())
    logs = directory / "agent"
    logs.mkdir(parents=True)
    shutil.copyfile(NATIVE_MINI, logs / NATIVE_MINI.name)
    agent = LockedMiniSweAgent(
        logs_dir=logs, model_name=native["info"]["config"]["model"]["model_name"],
        version="2.4.6")
    agent.session_id = "host-file-safety"
    return logs, agent


CONVERTED = ["trajectory.json", "trajectory.harbor.json"]


def test_mini_conversion_publishes_regular_files(tmp_path):
    logs, agent = mini_logs(tmp_path)

    agent.populate_context_post_run(AgentContext())

    for name in CONVERTED:
        assert (logs / name).is_file() and not (logs / name).is_symlink(), name
    Trajectory.model_validate_json((logs / "trajectory.json").read_bytes())
    assert list(logs.glob(".*.tmp")) == []


@pytest.mark.parametrize("planted", CONVERTED)
def test_mini_conversion_does_not_write_through_a_link_planted_at_an_output_name(
    tmp_path, planted,
):
    outside = host_file(tmp_path)
    logs, agent = mini_logs(tmp_path / "trial")
    (logs / planted).symlink_to(outside)

    with pytest.raises(OSError):
        agent.populate_context_post_run(AgentContext())

    assert outside.read_text() == HOST_TEXT


@pytest.mark.parametrize("planted", CONVERTED)
def test_mini_conversion_leaves_the_native_record_alone_when_an_output_name_is_its_hardlink(
    tmp_path, planted,
):
    logs, agent = mini_logs(tmp_path)
    native = logs / NATIVE_MINI.name
    os.link(native, logs / planted)

    agent.populate_context_post_run(AgentContext())

    assert native.read_bytes() == NATIVE_MINI.read_bytes()
    assert (logs / "trajectory.json").stat().st_nlink == 1
    Trajectory.model_validate_json((logs / "trajectory.json").read_bytes())


def test_mini_conversion_refuses_a_native_record_that_is_a_link(tmp_path):
    outside = host_file(tmp_path)
    outside.write_bytes(NATIVE_MINI.read_bytes())
    logs, agent = mini_logs(tmp_path / "trial")
    (logs / NATIVE_MINI.name).unlink()
    (logs / NATIVE_MINI.name).symlink_to(outside)

    with pytest.raises(OSError):
        agent.populate_context_post_run(AgentContext())

    assert not (logs / "trajectory.json").exists()
    assert outside.read_bytes() == NATIVE_MINI.read_bytes()


def claude_logs(directory: Path) -> tuple[Path, LockedClaudeCode]:
    logs = directory / "agent"
    sessions = logs / "sessions" / "projects" / "-work"
    sessions.mkdir(parents=True)
    shutil.copyfile(CLAUDE_SESSION, sessions / "session.jsonl")
    agent = LockedClaudeCode(
        logs_dir=logs, model_name="bedrock/us.anthropic.claude-sonnet-4-6")
    return logs, agent


def test_claude_conversion_publishes_a_regular_trace_file(tmp_path):
    logs, agent = claude_logs(tmp_path)

    agent.populate_context_post_run(AgentContext())

    assert (logs / "trajectory.json").is_file() and not (logs / "trajectory.json").is_symlink()
    Trajectory.model_validate_json((logs / "trajectory.json").read_bytes())


def test_claude_conversion_refuses_an_agent_left_trace_when_the_converter_writes_none(
    tmp_path, monkeypatch,
):
    logs, agent = claude_logs(tmp_path)
    (logs / "trajectory.json").write_text('{"agent_left": true}\n')
    monkeypatch.setattr(agent, "convert_native_record", lambda context: None)

    with pytest.raises(RuntimeError, match="produced no trajectory"):
        convert_in_host_staging(agent, AgentContext())

    assert json.loads((logs / "trajectory.json").read_text()) == {"agent_left": True}


def ordinary_mode(directory: Path) -> int:
    """The permission bits a file that this process creates normally receives."""
    reference = directory / "ordinary-file"
    reference.write_text("")
    return stat.S_IMODE(reference.stat().st_mode)


@pytest.mark.parametrize("make_logs", [mini_logs, claude_logs], ids=["mini", "claude"])
def test_converted_files_receive_the_mode_of_an_ordinarily_created_file(tmp_path, make_logs):
    """Publishing renames a new file over the name; it must not leave a private temporary file's mode."""
    logs, agent = make_logs(tmp_path / "trial")
    expected = ordinary_mode(tmp_path)

    agent.populate_context_post_run(AgentContext())

    converted = [logs / name for name in CONVERTED if (logs / name).is_file()]
    assert converted, "the conversion published no file"
    assert {stat.S_IMODE(path.stat().st_mode) for path in converted} == {expected}


def test_claude_conversion_does_not_write_through_a_link_planted_at_the_trace_name(tmp_path):
    outside = host_file(tmp_path)
    logs, agent = claude_logs(tmp_path / "trial")
    (logs / "trajectory.json").symlink_to(outside)

    with pytest.raises(OSError):
        agent.populate_context_post_run(AgentContext())

    assert outside.read_text() == HOST_TEXT


def test_claude_conversion_leaves_the_session_alone_when_the_trace_name_is_its_hardlink(
    tmp_path,
):
    logs, agent = claude_logs(tmp_path)
    session = logs / "sessions" / "projects" / "-work" / "session.jsonl"
    os.link(session, logs / "trajectory.json")

    agent.populate_context_post_run(AgentContext())

    assert session.read_bytes() == CLAUDE_SESSION.read_bytes()
    Trajectory.model_validate_json((logs / "trajectory.json").read_bytes())


def test_claude_conversion_refuses_a_session_file_that_is_a_link(tmp_path):
    outside = host_file(tmp_path)
    outside.write_bytes(CLAUDE_SESSION.read_bytes())
    logs, agent = claude_logs(tmp_path / "trial")
    session = logs / "sessions" / "projects" / "-work" / "session.jsonl"
    session.unlink()
    session.symlink_to(outside)

    with pytest.raises(OSError):
        agent.populate_context_post_run(AgentContext())

    assert not (logs / "trajectory.json").exists()


def valid_trace_outside(directory: Path) -> Path:
    path = directory / "outside" / "trace.json"
    path.parent.mkdir()
    shutil.copyfile(CAPTURE / "trajectory.json", path)
    return path


def test_retaining_a_trace_reads_only_a_regular_file(tmp_path):
    paths = TrialPaths(tmp_path / "trial")
    paths.mkdir()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    shutil.copyfile(CAPTURE / "trajectory.json", paths.agent_dir / "trajectory.json")
    _retain_trace(paths, run_dir, secrets=["unused-secret"])
    assert Trajectory.model_validate_json((run_dir / "trajectory.json").read_bytes())

    linked = TrialPaths(tmp_path / "linked-trial")
    linked.mkdir()
    (linked.agent_dir / "trajectory.json").symlink_to(valid_trace_outside(tmp_path))
    linked_run = tmp_path / "linked-run"
    linked_run.mkdir()

    with pytest.raises(OSError):
        _retain_trace(linked, linked_run, secrets=["unused-secret"])

    assert list(linked_run.iterdir()) == []


@pytest.fixture
def recorded_runtime(tmp_path, monkeypatch):
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(TASKS), "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
        "RS_MCP_COST_LIMIT_USD": "1.0",
    }.items():
        monkeypatch.setenv(name, value)
    run_dir = tmp_path / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    (run_dir / "launch.json").write_text("{}\n")
    return Runtime.from_env(), run_dir


def test_a_recorded_trace_is_served_only_from_a_regular_file(tmp_path, recorded_runtime):
    runtime, run_dir = recorded_runtime
    shutil.copyfile(CAPTURE / "trajectory.json", run_dir / "trajectory.json")
    served = runtime.get_trace(RUN_ID)
    assert served == json.loads((CAPTURE / "trajectory.json").read_text())

    (run_dir / "trajectory.json").unlink()
    (run_dir / "trajectory.json").symlink_to(valid_trace_outside(tmp_path))

    with pytest.raises(ToolError, match="Trace unavailable"):
        runtime.get_trace(RUN_ID)


@pytest.mark.anyio
async def test_a_launch_does_not_return_a_host_file_named_by_an_artifact_link(
    completed_job, monkeypatch, tmp_path,
):
    """An artifact that is a link is not an artifact the task produced."""
    from mcp_adapter import runtime as runtime_module

    outside = host_file(tmp_path)
    create = runtime_module.Job.create

    async def create_with_a_link(config):
        job = await create(config)
        (answer,) = job.job_dir.glob("*/artifacts/work/answer.txt")
        answer.unlink()
        answer.symlink_to(outside)
        return job

    monkeypatch.setattr(runtime_module.Job, "create", staticmethod(create_with_a_link))

    launch = await Runtime.from_env().launch_task("constraint-no-network", MODEL)

    assert HOST_TEXT.strip() not in json.dumps(launch)
    assert launch["artifacts"] == {}
    assert launch["missing_artifacts"] == ["/work/answer.txt"]
    assert outside.read_text() == HOST_TEXT


REPLAY_INPUTS = {
    "trace": CAPTURE / "trajectory.json",
    "native": NATIVE_MINI,
    "mapping": EVIDENCE / "replay/constraint-no-network.mapping.json",
}


def run_replay(output: Path, **overrides: Path) -> subprocess.CompletedProcess:
    arguments = {"interpreter-root": INTERPRETER, **REPLAY_INPUTS, **overrides, "output": output}
    return subprocess.run(
        [sys.executable, str(PROJECT / "scripts/replay_obligation_case.py"),
         *(part for name, path in arguments.items() for part in (f"--{name}", str(path)))],
        cwd=PROJECT, capture_output=True, text=True, check=False,
    )


def test_a_replaced_replay_output_keeps_its_mode(tmp_path):
    """The report replaces the output file; the file's permission bits stay as they were."""
    output = tmp_path / "report.json"
    output.write_text("{}\n")
    output.chmod(0o640)

    result = run_replay(output)

    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text())["checks_passed"] is True
    assert stat.S_IMODE(output.stat().st_mode) == 0o640


@pytest.mark.parametrize("protected", ["trace", "interpreter"])
def test_replay_output_that_is_a_hardlink_to_a_protected_file_does_not_write_through_it(
    tmp_path, protected,
):
    """The report lands as a new file; the file it was linked to keeps its bytes."""
    overrides = {}
    if protected == "trace":
        victim = tmp_path / "copied-trace.json"
        shutil.copyfile(REPLAY_INPUTS["trace"], victim)
        overrides["trace"] = victim
    else:
        interpreter = tmp_path / "interpreter"
        shutil.copytree(INTERPRETER, interpreter)
        victim = interpreter / "src/rs_metalang_ref/monitor.py"
        overrides["interpreter-root"] = interpreter
    before = victim.read_bytes()
    output = tmp_path / "report.json"
    os.link(victim, output)

    result = run_replay(output, **overrides)

    assert result.returncode == 0, result.stderr
    assert victim.read_bytes() == before
    assert json.loads(output.read_text())["checks_passed"] is True


def test_a_changed_non_monitor_reference_file_is_refused(tmp_path):
    interpreter = tmp_path / "interpreter"
    shutil.copytree(INTERPRETER, interpreter)
    (interpreter / "src/rs_metalang_ref/events.py").write_text("changed = True\n")

    result = run_replay(tmp_path / "report.json", **{"interpreter-root": interpreter})

    assert result.returncode != 0
    assert "unchanged" in result.stderr or "differs" in result.stderr
    assert not (tmp_path / "report.json").exists()


def test_a_changed_reference_manifest_is_refused_even_when_its_hashes_are_updated(tmp_path):
    interpreter = tmp_path / "interpreter"
    shutil.copytree(INTERPRETER, interpreter)
    source = json.loads((interpreter / "SOURCE.json").read_text())
    changed = interpreter / "src/rs_metalang_ref/events.py"
    changed.write_text("changed = True\n")
    source["unchanged_source_files"]["src/rs_metalang_ref/events.py"] = hashlib.sha256(
        changed.read_bytes()).hexdigest()
    (interpreter / "SOURCE.json").write_text(json.dumps(source))

    result = run_replay(tmp_path / "report.json", **{"interpreter-root": interpreter})

    assert result.returncode != 0
    assert "canonical manifest" in result.stderr
    assert not (tmp_path / "report.json").exists()
