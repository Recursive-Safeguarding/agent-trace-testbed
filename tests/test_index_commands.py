"""The commands that INDEX.md documents succeed as written and print what the guide says they print.

A reader runs the guide's bash blocks from the checkout root. Its campaign block ends with a line that says
every recorded file matches; a block that exits non-zero or prints a FAILED line shows that reader a failure on a
package that the guide describes as checked. RUNBOOK.md's offline commands are run by
tests/test_runbook_commands.py and by the package checker itself, and RESULTS.md documents none.
"""

from __future__ import annotations

from pathlib import Path
import re

from markdown_it import MarkdownIt
import pytest

from tests.test_runbook_commands import run_as_the_runbook_reader

PROJECT = Path(__file__).resolve().parents[1]
INDEX = PROJECT / "evidence" / "trace-testbed-2026-10-29" / "INDEX.md"


def documented_commands() -> list[tuple[str, str | None]]:
    """Each bash block of INDEX.md, with the text block that follows it directly when one does."""
    fences = [token for token in MarkdownIt("commonmark").parse(INDEX.read_text()) if token.type == "fence"]
    commands = []
    for position, fence in enumerate(fences):
        if fence.info.split()[:1] != ["bash"]:
            continue
        after = fences[position + 1] if position + 1 < len(fences) else None
        commands.append((fence.content, after.content if after is not None and after.info.split()[:1] == ["text"] else None))
    return commands


def test_the_index_documents_the_campaign_check_and_the_package_check():
    blocks = [command for command, _ in documented_commands()]
    assert any("capture-campaign" in block for block in blocks)
    assert any("protocol/package-check.py" in block for block in blocks)


def test_the_index_documents_the_trace_check_of_a_november_claude_code_run():
    """The folder of such a run leaves out the task file that the validator reads, so the validator refuses it as it ships."""
    blocks = [command for command, _ in documented_commands()]
    assert any("validate_trace_capture.py" in block and "/capture-campaign/" in block for block in blocks)


def test_each_test_that_the_index_names_is_in_the_package():
    """INDEX.md also gives commands for single tests in its sentences. The suite runs these tests, so a reader's command
    works if each test exists under the name that the guide gives."""
    named = re.findall(r"`python -m pytest -q (tests/\w+\.py)::(\w+)`", INDEX.read_text())
    missing = [f"{file}::{name}" for file, name in named if f"\ndef {name}(" not in (PROJECT / file).read_text()]
    assert named and not missing, missing


@pytest.mark.parametrize("position", range(len(documented_commands())))
def test_a_documented_index_command_succeeds_as_written(position, tmp_path):
    command, documented_output = documented_commands()[position]

    result = run_as_the_runbook_reader(command, tmp_path / "package-check")

    shown = result.stdout + result.stderr
    assert result.returncode == 0, f"exit {result.returncode}:\n{shown[-2000:]}"
    assert "FAILED" not in shown, shown[-2000:]
    if documented_output is not None:
        assert result.stdout == documented_output, f"the guide says it prints:\n{documented_output}\nit prints:\n{result.stdout}"
