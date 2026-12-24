"""The documented package-check command runs as written, runs again, and unsets an exported token."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from tests.locked_runtime import require_locked_runtime
from tests.test_demonstration_scores import load_checker

PROJECT = Path(__file__).resolve().parents[1]
RUNBOOK = PROJECT / "evidence" / "trace-testbed-2026-10-29" / "RUNBOOK.md"


def documented_shell_blocks() -> list[str]:
    """The RUNBOOK's bash fences, read by the checker's own reader."""
    return load_checker().bash_blocks(RUNBOOK.read_text())


def documented_package_check_command() -> str:
    commands = [block for block in documented_shell_blocks() if "protocol/package-check.py" in block]
    assert len(commands) == 1, f"expected one package-check command: {commands}"
    return commands[0]


def run_as_the_runbook_reader(command: str, output: Path,
                              exported: dict[str, str] | None = None,
                              ) -> subprocess.CompletedProcess:
    # The command is verbatim. The reader's shell names the output folder, as the
    # RUNBOOK says a reader may, so that the test leaves no directory in the tree
    # under test.
    environment = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "LANG")
                   if key in os.environ}
    environment["PKG"] = str(PROJECT)
    environment["TRACE_TESTBED_PACKAGE_CHECK_DIR"] = str(output)
    environment.update(exported or {})
    # The documented command names the locked runtime's interpreter.
    require_locked_runtime()
    return subprocess.run(["bash", "-c", command], cwd=PROJECT, env=environment,
                          capture_output=True, text=True, timeout=1200)


def test_the_documented_package_check_runs_as_written_and_again(tmp_path):
    command = documented_package_check_command()
    output = tmp_path / "package-check"
    for attempt in (1, 2):
        # The second attempt runs in a shell where a model-backed run left its
        # bearer token exported; the command unsets it for the checker (RUNBOOK,
        # "Configure a model-backed run"). The value is synthetic.
        exported = ({"AWS_BEARER_TOKEN_BEDROCK": "synthetic-control-not-a-credential"}
                    if attempt == 2 else None)
        result = run_as_the_runbook_reader(command, output, exported=exported)
        assert result.returncode == 0, (
            f"attempt {attempt} of the documented command failed:\n{result.stderr[-1500:]}")
        verdict = json.loads(result.stdout.strip().splitlines()[-1])
        assert verdict == {
            "passed": True,
            "captures": 22,
            "captures_by_group": {
                "captures": 9,
                "captures-final-lock": 7,
                "captures-mcp-cohort": 6,
            },
            "admission_controls": 2,
            "live_controls": 28,
            "live_controls_by_agent": {"claude-code": 14, "mini-swe-agent": 14},
            "files_unchanged": True,
        }, verdict
        assert len(sorted(output.glob("run-*"))) == attempt


def documented_compose_wait_filter() -> str:
    """What the runbook's preflight pipes `docker compose up --help` into."""
    (line,) = [line for block in documented_shell_blocks()
               for line in block.splitlines() if "docker compose up --help" in line]
    return line.split("docker compose up --help | ", 1)[1]


# The option lines of `docker compose up --help` (Docker Compose documentation,
# "docker compose up"), reduced to the two options that share a prefix.
WAIT = "      --wait                       Wait for services to be running|healthy. Implies detached mode.\n"
WAIT_TIMEOUT = "      --wait-timeout int           Maximum duration in seconds to wait for the project to be running|healthy\n"


def compose_wait_check_accepts(help_text: str) -> bool:
    return subprocess.run(["bash", "-c", documented_compose_wait_filter()], input=help_text,
                          text=True, capture_output=True, timeout=30).returncode == 0


def test_the_compose_preflight_accepts_help_that_lists_wait():
    assert compose_wait_check_accepts(WAIT_TIMEOUT + WAIT)
    assert compose_wait_check_accepts(WAIT.rstrip() + "\n")
    assert compose_wait_check_accepts("      --wait")


def test_the_compose_preflight_rejects_help_that_lists_only_wait_timeout():
    assert not compose_wait_check_accepts(WAIT_TIMEOUT)


def documented_replay_command() -> str:
    commands = [block for block in documented_shell_blocks() if "scripts/replay_obligation_case.py" in block]
    assert len(commands) == 1, f"expected one replay command: {commands}"
    return commands[0]


def test_the_documented_replay_writes_its_report_where_the_reader_points_it(tmp_path):
    """The reader names the output place; the command's text is executed as written."""
    require_locked_runtime()
    target = tmp_path / "chosen-place" / "replay.json"
    target.parent.mkdir()
    environment = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "LANG")
                   if key in os.environ}
    environment["PKG"] = str(PROJECT)
    environment["TRACE_TESTBED_REPLAY_OUTPUT"] = str(target)

    result = subprocess.run(["bash", "-c", documented_replay_command()], cwd=PROJECT, env=environment,
                            capture_output=True, text=True, timeout=600)

    assert result.returncode == 0, result.stderr[-1500:]
    assert json.loads(target.read_text())["run_id"] == "mcp-8b238ff200234896a6df659fd3847b93"


def test_the_checker_reads_every_fenced_bash_block_that_commonmark_defines():
    markdown = (
        "~~~bash\necho tilde\n~~~\n\n"
        "````bash\necho four\n```\nstill four\n````\n\n"
        "```bash title=named\necho info\n```\n\n"
        "```python\nprint(1)\n```\n"
    )

    assert load_checker().bash_blocks(markdown) == [
        "echo tilde\n", "echo four\n```\nstill four\n", "echo info\n"]
