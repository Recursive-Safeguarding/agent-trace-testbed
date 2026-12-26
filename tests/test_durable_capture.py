"""An interrupted action stays in the native and ATIF records.

A stock agent saves its record only when a whole step completes, so a kill
between a command's effect and that save would drop the command from both
records. These tests pin the contract: the call is durable before its command
runs, each result is durable once its command returned, and an interrupted
call stays present with no invented result.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from minisweagent.run.mini import app as mini_swe_agent_cli
import pytest
import typer.main

from mcp_adapter.locked_agent import LockedMiniSweAgent

REPO = Path(__file__).resolve().parents[1]


def make_agent(tmp_path: Path) -> LockedMiniSweAgent:
    return LockedMiniSweAgent(
        logs_dir=tmp_path, model_name="bedrock/converse/anthropic.claude-sonnet-4-6",
        version="2.4.6", durable_module=str(REPO / "mcp_adapter" / "durable_agent.py"),
    )


class RecordingEnvironment:
    """Harbor's environment as install() sees it: each uploaded file is kept."""

    def __init__(self) -> None:
        self.uploads: list[tuple[bytes, str]] = []

    async def upload_file(self, source_path, target_path) -> None:
        self.uploads.append((Path(source_path).read_bytes(), target_path))


def selected_agent_class(agent) -> str:
    """The agent class mini-swe-agent's own command line selects from the flags the launch builds."""
    command = typer.main.get_command(mini_swe_agent_cli)
    parsed = command.make_context("mini-swe-agent", shlex.split(agent.build_cli_flags())).params
    assert parsed["agent_class"] is not None, "the launch's flags select no agent class"
    return parsed["agent_class"]


def test_install_writes_the_toolchain_as_root_and_checks_the_cli_as_the_task_user(tmp_path):
    """The module lands in the root-owned toolchain with setup privileges, and
    the task user that runs the container CLI can run its lock checks.

    The task images leave the agent user without write access to
    /opt/mini-swe-agent. Upstream's installed-agent contract is exec_as_root
    for system installs and exec_as_agent for user-level checks; the write
    follows the first, the lock verification the second. The Docker installation
    smoke executes the import itself.
    """
    agent = make_agent(tmp_path)
    agent_commands = []
    root_commands = []

    async def record_agent(environment, command, **kwargs):
        agent_commands.append(command)

    async def record_root(environment, command, **kwargs):
        root_commands.append(command)

    agent.exec_as_agent = record_agent
    agent.exec_as_root = record_root
    environment = RecordingEnvironment()
    asyncio.run(agent.install(environment=environment))
    # The lock check stays a user-level read.
    assert any("mini-swe-agent --help" in command for command in agent_commands)
    # The module is uploaded, then put in place with setup privileges.
    module = (REPO / "mcp_adapter" / "durable_agent.py").read_bytes()
    ((uploaded, target),) = environment.uploads
    assert uploaded == module
    writes = [command for command in root_commands if "rs_durable_agent" in command]
    assert len(writes) == 1, root_commands
    assert f"install -m 0644 {target} " in writes[0]


def wait_for_marker(marker: Path, deadline: float = 60.0) -> None:
    limit = time.monotonic() + deadline
    while time.monotonic() < limit:
        if marker.exists():
            return
        time.sleep(0.05)
    raise AssertionError(f"Effect marker {marker} never appeared; runner failed early")


def interrupt_at_marker(runner: subprocess.Popen, marker: Path, deadline: float = 60.0) -> None:
    try:
        wait_for_marker(marker, deadline)
    finally:
        try:
            os.killpg(runner.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        runner.wait(timeout=30)


def test_missing_marker_still_reaps_the_runner(tmp_path):
    runner = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        with pytest.raises(AssertionError, match="never appeared"):
            interrupt_at_marker(runner, tmp_path / "missing", deadline=0)
        assert runner.returncode == -signal.SIGKILL
    finally:
        if runner.poll() is None:
            runner.kill()
            runner.wait()


def run_until_interrupted(tmp_path: Path, agent_class: str, *,
                          single_message: bool = False) -> dict:
    """Start the runner, wait for the second command's effect, SIGKILL the group."""
    work = tmp_path / "work"
    work.mkdir()
    marker = work / "second-action-effect"
    output_path = tmp_path / "native" / "mini-swe-agent.trajectory.json"
    output_path.parent.mkdir()
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({
        "task": "Write the marker and stay busy.",
        "first_command": "echo first",
        "second_command": f"touch {marker} && sleep 300",
        "cwd": str(work),
        "output_path": str(output_path),
        "agent_class": agent_class,
        "single_message": single_message,
    }))
    runner = subprocess.Popen(
        [sys.executable, str(REPO / "tests" / "durable_agent_runner.py"), str(spec_path)],
        cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    interrupt_at_marker(runner, marker)
    return json.loads(output_path.read_text())


def native_calls_and_results(native: dict) -> tuple[list[str], list[str]]:
    calls = [call["id"] for message in native["messages"]
             if message.get("role") == "assistant"
             for call in message.get("tool_calls") or []]
    results = [message["tool_call_id"] for message in native["messages"]
               if message.get("role") == "tool"]
    return calls, results


def recovered_atif(tmp_path: Path, native: dict):
    """The ATIF trace the production post-run hook recovers from a native record."""
    from harbor.agents.installed.mini_swe_agent import convert_and_save_trajectory
    from harbor.models.agent.context import AgentContext
    from harbor.models.trajectories import Trajectory

    logs = tmp_path / "hook-logs"
    logs.mkdir()
    copied_native = logs / "mini-swe-agent.trajectory.json"
    copied_native.write_text(json.dumps(native))
    stock = logs / "stock-trajectory.json"
    convert_and_save_trajectory(copied_native, stock, "trace-testbed-durable-replay")
    # The production post-run hook restores native call IDs on the converted trace.
    agent = LockedMiniSweAgent(
        logs_dir=logs, model_name="bedrock/converse/anthropic.claude-sonnet-4-6",
        version="2.4.6",
    )
    agent.session_id = "trace-testbed-durable-replay"
    (logs / "trajectory.json").write_bytes(stock.read_bytes())
    agent.populate_context_post_run(AgentContext())
    recovered = Trajectory.model_validate_json((logs / "trajectory.json").read_bytes())
    return recovered, logs, copied_native


def run_two_turns_to_completion(tmp_path: Path, *, output_folder_exists: bool = True) -> tuple[dict, dict]:
    """Run two turns that both finish; return the native record and the
    checkpoint as it stood while the second turn's second call ran."""
    work = tmp_path / "work"
    work.mkdir()
    output_path = tmp_path / "native" / "mini-swe-agent.trajectory.json"
    if output_folder_exists:
        output_path.parent.mkdir()
    during = work / "checkpoint-during-turn-two.json"
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({
        "task": "Run one command in the first turn and two in the second.",
        "first_command": "printf first-turn-output",
        # The second call copies the checkpoint the agent wrote when the first
        # call of this turn returned, before the turn finished.
        "second_turn_commands": ["printf second-turn-output", f"cp {output_path} {during}"],
        "cwd": str(work),
        "output_path": str(output_path),
        "agent_class": selected_agent_class(make_agent(tmp_path)),
        "step_limit": 2,
    }))
    runner = subprocess.run(
        [sys.executable, str(REPO / "tests" / "durable_agent_runner.py"), str(spec_path)],
        cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)},
        capture_output=True, text=True, timeout=300,
    )
    assert runner.returncode == 0, runner.stderr
    return json.loads(output_path.read_text()), json.loads(during.read_text())


def test_every_turn_records_the_result_of_its_own_call(tmp_path):
    """Each tool result answers its own call, in the native record, the
    checkpoint and the ATIF trace.

    Bedrock refuses a conversation whose tool result names another call than
    the one the preceding assistant message made (HTTP 400, "Expected
    toolResult blocks ... for the following Ids"), so an observation cache
    must not outlive the turn that filled it.
    """
    native, checkpoint = run_two_turns_to_completion(tmp_path)

    messages = native["messages"]
    answered = []
    for position, message in enumerate(messages):
        if message.get("role") != "assistant":
            continue
        call_ids = [call["id"] for call in message.get("tool_calls") or []]
        results = []
        for follower in messages[position + 1:]:
            if follower.get("role") != "tool":
                break
            results.append(follower)
        assert [result["tool_call_id"] for result in results] == call_ids, (
            f"the results after assistant message {position} answer "
            f"{[result['tool_call_id'] for result in results]}, not its calls {call_ids}")
        answered.extend((result["tool_call_id"], result["content"]) for result in results)
    assert [call_id for call_id, _ in answered] == [
        "offline-call-1", "offline-call-2", "offline-call-3"]
    content = dict(answered)
    assert "first-turn-output" in content["offline-call-1"]
    assert "second-turn-output" in content["offline-call-2"]
    assert "first-turn-output" not in content["offline-call-2"], content["offline-call-2"]

    # The durable checkpoint taken while the second turn's second call ran
    # holds the first call's result of that turn, and it is that turn's own.
    last_assistant = max(index for index, message in enumerate(checkpoint["messages"])
                         if message.get("role") == "assistant")
    pending = [(message["tool_call_id"], message["content"])
               for message in checkpoint["messages"][last_assistant + 1:]]
    assert [call_id for call_id, _ in pending] == ["offline-call-2"], pending
    assert "second-turn-output" in pending[0][1], pending
    assert pending[0][1] == content["offline-call-2"], (
        "a recorded observation changed between its checkpoint and the final record")

    # The ATIF trace pairs each observation with its own call.
    recovered, _, _ = recovered_atif(tmp_path, native)
    observations = [result for step in recovered.steps if step.observation
                    for result in step.observation.results]
    source_call_ids = [result.source_call_id for result in observations]
    assert len(source_call_ids) == len(set(source_call_ids)), source_call_ids
    observed = {result.source_call_id: result.content for result in observations}
    assert "first-turn-output" in observed["offline-call-1"]
    assert "second-turn-output" in observed["offline-call-2"]
    assert "first-turn-output" not in observed["offline-call-2"], observed["offline-call-2"]


def test_the_first_checkpoint_creates_the_folder_the_record_is_written_to(tmp_path):
    """The call is durable before its command runs, also when nothing has made the record's folder yet."""
    native, _ = run_two_turns_to_completion(tmp_path, output_folder_exists=False)

    assert native_calls_and_results(native) == (
        ["offline-call-1", "offline-call-2", "offline-call-3"],
        ["offline-call-1", "offline-call-2", "offline-call-3"])


def test_interrupted_action_remains_in_native_and_atif_records(tmp_path):
    native = run_until_interrupted(tmp_path, selected_agent_class(make_agent(tmp_path)))
    calls, results = native_calls_and_results(native)
    assert calls == ["offline-call-1", "offline-call-2"]
    assert results == ["offline-call-1"], "The interrupted call keeps no invented result"

    from mcp_adapter.capture_validation import validate_capture

    recovered, logs, copied_native = recovered_atif(tmp_path, native)
    agent_steps = [step for step in recovered.steps if step.tool_calls]
    assert [call.tool_call_id for step in agent_steps for call in step.tool_calls] == [
        "offline-call-1", "offline-call-2"
    ]
    assert agent_steps[0].observation is not None
    assert agent_steps[1].observation is None, (
        "An interrupted call has no observation; none may be invented"
    )

    capture = tmp_path / "capture"
    (capture / "harbor" / "trial" / "agent").mkdir(parents=True)
    (capture / "trajectory.json").write_bytes((logs / "trajectory.json").read_bytes())
    shutil.copyfile(
        copied_native,
        capture / "harbor" / "trial" / "agent" / "mini-swe-agent.trajectory.json",
    )
    report = validate_capture(capture)
    assert report["native_call_count"] == 2
    assert report["native_result_count"] == 1


def test_interrupted_sibling_call_in_one_message_gets_no_invented_observation(tmp_path):
    """Two calls in ONE assistant message: the effect of the running sibling
    exists, yet no observation may claim it did not execute."""
    native = run_until_interrupted(
        tmp_path, selected_agent_class(make_agent(tmp_path)), single_message=True)
    calls, results = native_calls_and_results(native)
    assert calls == ["offline-call-1", "offline-call-2"]
    assert results == ["offline-call-1"], (
        "The interrupted sibling call keeps no invented result"
    )
    invented = [
        message for message in native["messages"]
        if message.get("tool_call_id") == "offline-call-2"
    ]
    assert not invented, (
        "A call whose effect exists must stay in the checkpoint without any "
        f"observation: {invented}"
    )


SAVE_UNDER_A_SIZE_LIMIT = """
import resource, sys
from pathlib import Path
from types import SimpleNamespace
from mcp_adapter.durable_agent import DurableInteractiveAgent

class Record:
    def __init__(self, size, path):
        self.size, self.messages = size, []
        self.config = SimpleNamespace(output_path=path)
    def serialize(self, *extra_dicts):
        return {"messages": [{"role": "user", "content": "x" * self.size}]}
    # The mid-step checkpoint is written by the agent's one save.
    save = DurableInteractiveAgent.save

path, writer = Path(sys.argv[1]), sys.argv[2]
def write(size):
    if writer == "end-of-step save":
        DurableInteractiveAgent.save(Record(size, path), path)
    else:
        DurableInteractiveAgent._replace_checkpoint(Record(size, path))
path.parent.mkdir(parents=True, exist_ok=True)
write(1_000)
before = path.read_bytes()
limit = len(before) + 4_096
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
try:
    write(100_000)
except OSError as exc:
    print("write failed with errno", exc.errno)
else:
    print("write succeeded")
print("previous checkpoint", "unchanged" if path.read_bytes() == before else "changed")
"""


@pytest.mark.parametrize("writer", ["end-of-step save", "mid-step checkpoint"])
def test_a_failed_write_keeps_the_previous_checkpoint_byte_for_byte(tmp_path, writer):
    """A checkpoint write that cannot finish leaves the last complete one exactly as it was.

    Both writers are covered: the end-of-step save and the checkpoint taken
    before an action and after each completed command. The process's
    file-size limit makes the second, larger write fail partway. Rewriting the
    record in place would leave a truncated file; replacing it from a finished
    temporary file leaves the previous bytes untouched.
    """
    if not hasattr(signal, "SIGXFSZ"):
        pytest.skip("needs a POSIX file-size limit")
    path = tmp_path / "native" / "mini-swe-agent.trajectory.json"
    result = subprocess.run(
        [sys.executable, "-c", SAVE_UNDER_A_SIZE_LIMIT, str(path), writer],
        cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)},
        capture_output=True, text=True, timeout=120,
    )
    assert "write failed with errno 27" in result.stdout, result.stdout + result.stderr
    assert "previous checkpoint unchanged" in result.stdout, result.stdout


def test_stock_agent_loses_the_interrupted_action(tmp_path):
    """The upstream InteractiveAgent, killed the same way, drops the call the durable class keeps."""
    native = run_until_interrupted(tmp_path, "interactive")
    calls, _ = native_calls_and_results(native)
    assert calls == ["offline-call-1"], (
        "If the stock agent starts persisting mid-step, this documenting test "
        "and the durable class's reason to exist both need review"
    )
