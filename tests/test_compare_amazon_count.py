"""Amazon's own count of the model calls, compared with the agents' logs of all 214 ordinary runs.

The expected numbers are the sums and the rows of Amazon's three tables.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence/trace-testbed-2026-10-29"
CLAUDE_CODE_RUN = "capture-campaign-2026-12-04/mcp-0161ddda429d4fce9e1fe415bbbdfa58"
CLAUDE_CODE_LOG = "harbor/*/agent/sessions/projects/*/*.jsonl"
MINI_SWE_AGENT_RUN = "capture-open-weights-2026-12-23/mcp-06f18af2246a4e69811f39ecd72d5f72"
MINI_SWE_AGENT_LOG = "harbor/*/agent/mini-swe-agent.trajectory.json"


def compare(evidence):
    """Run the program as a reader does. Give its exit code and its lines without the padding."""
    result = subprocess.run(
        [sys.executable, ROOT / "scripts/compare_amazon_count.py", evidence],
        capture_output=True, text=True, timeout=300,
    )
    return result.returncode, [" ".join(line.split()) for line in result.stdout.splitlines()], result.stderr


def with_changed_log(folder, run, log, change):
    """Fill a folder with links to the real evidence and a copy of one run whose log is changed."""
    for name in ("amazon-call-count", "capture-campaign-2026-12-04", "capture-open-weights-2026-12-23", "document-request-2026-12-25"):
        (folder / name).mkdir()
        for original in (EVIDENCE / name).iterdir():
            (folder / name / original.name).symlink_to(original)
    (folder / run).unlink()
    shutil.copytree(EVIDENCE / run, folder / run)
    (path,) = (folder / run).glob(log)
    path.write_text(change(path.read_text()))
    return folder


def claude_code_without_last_call(text):
    events = [json.loads(line) for line in text.splitlines()]
    last = [event["message"]["id"] for event in events if event.get("type") == "assistant"][-1]
    kept = [event for event in events if event.get("type") != "assistant" or event["message"]["id"] != last]
    return "\n".join(map(json.dumps, kept))


def mini_swe_agent_responses(document):
    return [message for message in document["messages"] if (message.get("extra") or {}).get("response")]


def mini_swe_agent_without_last_call(text):
    document = json.loads(text)
    document["messages"].remove(mini_swe_agent_responses(document)[-1])
    return json.dumps(document)


def mini_swe_agent_with_one_more_token(text):
    document = json.loads(text)
    mini_swe_agent_responses(document)[-1]["extra"]["response"]["usage"]["completion_tokens"] += 1
    return json.dumps(document)


def test_the_logs_of_the_ordinary_runs_hold_every_call_that_amazon_counted():
    code, lines, errors = compare(EVIDENCE)
    assert (code, errors) == (0, "")
    december_4, december_23 = "421 80,135 42,164 4,691,717 135,429", "349 970,590 23,541 0 0"
    start = lines.index("120 ordinary runs, 2026-12-04")
    assert lines[start + 1:start + 3] == [f"Amazon {december_4}", f"our logs {december_4}"]
    start = lines.index("30 ordinary runs, 2026-12-23")
    assert lines[start + 1:start + 3] == [f"Amazon {december_23}", f"our logs {december_23}"]
    december_25 = "603 2,308,924 114,304 3,650,581 166,764"
    start = lines.index("64 ordinary runs, 2026-12-25")
    assert lines[start + 1:start + 4] == [f"Amazon {december_25}", f"our logs {december_25}", "58 of 58 steps are equal"]


@pytest.mark.parametrize(
    ("run", "log", "change", "step", "amazon", "ours"),
    [
        pytest.param(CLAUDE_CODE_RUN, CLAUDE_CODE_LOG, claude_code_without_last_call,
                     "2026-12-04T11:45:00Z global.anthropic.claude-haiku-5-5",
                     "Amazon 5 10 758 75,980 19,796", "our logs 4 8 ", id="a call missing, Claude Code"),
        pytest.param(MINI_SWE_AGENT_RUN, MINI_SWE_AGENT_LOG, mini_swe_agent_without_last_call,
                     "2026-12-23T16:48:00Z qwen.qwen3-coder-next",
                     "Amazon 14 53,500 928 0 0", "our logs 13 ", id="a call missing, mini-swe-agent"),
        pytest.param(MINI_SWE_AGENT_RUN, MINI_SWE_AGENT_LOG, mini_swe_agent_with_one_more_token,
                     "2026-12-23T16:48:00Z qwen.qwen3-coder-next",
                     "Amazon 14 53,500 928 0 0", "our logs 14 53,500 929 0 0", id="one token too many"),
    ],
)
def test_a_log_that_differs_from_amazons_count_is_found(tmp_path, run, log, change, step, amazon, ours):
    code, lines, errors = compare(with_changed_log(tmp_path, run, log, change))
    assert (code, errors) == (1, "")
    place = lines.index(step)
    assert lines[place + 1] == amazon
    assert lines[place + 2].startswith(ours)


def test_the_fourteen_calls_without_a_public_log_are_shown():
    """Amazon counted 14 calls more before the ordinary runs. The README beside the tables explains them."""
    _, lines, _ = compare(EVIDENCE)
    lines = lines[lines.index("28 control runs, 2026-12-04"):]
    assert lines[1].startswith("Amazon 81 ") and lines[2].startswith("our logs 67 ")
    different = [line for line in lines if line.startswith("2026-12-04T")]
    assert different == [f"2026-12-04T11:{minute}:00Z global.openai.gpt-6.1-terra" for minute in (25, 35)]
    place = lines.index(different[0])
    assert lines[place + 1:place + 3] == ["Amazon 12 4,344 1,054 4,440 3,594", "our logs 0 0 0 0 0"]
