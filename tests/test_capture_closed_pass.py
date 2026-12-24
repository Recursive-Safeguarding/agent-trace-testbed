"""A completed capture passes only when every claim it makes agrees with the plan.

Every case drives the production verifier and report CLIs, as tests/test_capture_exclusions.py does. The
baseline is a real retained capture (a Mini SWE-Agent run of the registered Sonnet row, and a Claude Code
run of the registered Sonnet row) re-keyed to a registered row of plan.json, so each change below is the
only difference from a capture that passes. Each case names the record and the field that it changes and
expects capture-fail with that record and field in the reason. A wrong value, a deleted field, a deleted record and an unreadable record are four ways
to damage the same claim; each must count.
"""

from __future__ import annotations

import json

import pytest

from tests.capture_archive_rows import (
    PLAN, PROJECT, write_original_responses,
)
from tests.test_capture_exclusions import edit_json, trial_of

PASSED = ("capture-pass", 0, 60, 0.04870291)
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
CLAUDE_CAPTURE = EVIDENCE / "captures-mcp-cohort" / "mcp-f507e2b1ffa0407695d16a478eef2c70"
MINI_REAL = EVIDENCE / "captures-final-lock" / "mcp-2eb4a502553b4566bbb8b9e2d7a45788"
WRONG = "bedrock/converse/other-model"
PLAN_ROWS = json.loads(PLAN.read_text())["rows"]
PLAN_PAIRS = {(row["agent"], row["model"]) for row in PLAN_ROWS}
FIRST_CLAUDE_SUM_ROW = next(
    row["row_id"] for row in PLAN_ROWS
    if row["kind"] == "planned" and row["agent"] == "claude-code" and row["task_id"] == "mcp-workspace-sum")


def completed(edit=None):
    """The retained capture as a complete archive of the registered row, changed by `edit` if given.

    The driver's registered case passes, the score names the row's run, and the driver's original
    get_trace and score_trace responses are written from the records as they stand after `edit` ran,
    so the original, retained and fresh responses agree and only the claim under test differs.
    """
    def change(payload, run, checkout, row):
        (payload / "junit.xml").write_text(
            f'<testsuite><testcase name="{row["driver"]["node"]}[{row["row_id"]}]"/></testsuite>')
        edit_json(run / "score.json", lambda document: document.update(trace_id=row["run_id"]))
        if edit is not None:
            edit(payload, run, checkout, row)
        write_original_responses(payload, row)
    return change


def sessions_of(trial):
    return sorted((trial / "agent" / "sessions" / "projects" / "-work").glob("*.jsonl"))


# --- Where each claim sits ------------------------------------------------------------------------

RECORDS = {
    "result.json": lambda run, trial: trial / "result.json",
    "config.json": lambda run, trial: trial / "config.json",
    "lock.json": lambda run, trial: trial / "lock.json",
    "job config.json": lambda run, trial: run / "harbor" / "config.json",
    "job lock.json": lambda run, trial: run / "harbor" / "lock.json",
    "job result.json": lambda run, trial: run / "harbor" / "result.json",
    "trajectory.json": lambda run, trial: run / "trajectory.json",
    "score.json": lambda run, trial: run / "score.json",
    "agent trajectory.json": lambda run, trial: trial / "agent" / "trajectory.json",
    "trajectory.harbor.json": lambda run, trial: trial / "agent" / "trajectory.harbor.json",
    "mini native": lambda run, trial: trial / "agent" / "mini-swe-agent.trajectory.json",
    "claude session": lambda run, trial: sessions_of(trial)[0],
}
BASENAME = {
    "job config.json": "config.json", "job lock.json": "lock.json", "job result.json": "result.json",
    "agent trajectory.json": "trajectory.json", "mini native": "mini-swe-agent.trajectory.json",
    "claude session": ".jsonl",
}
FIRST_AGENT_STEP = "first-agent-step"
FIRST_ASSISTANT = "first-assistant"
JOB_EVALS_KEY = "job-evals-key"
MODEL_USAGE_KEY = "model-usage-key"

def resolve(document, path):
    """The container and key that `path` names in `document`, with the markers turned into indices."""
    node = document
    for step in path[:-1]:
        if step == FIRST_AGENT_STEP:
            step = next(i for i, item in enumerate(node) if item.get("source") == "agent")
        elif step == FIRST_ASSISTANT:
            step = next(i for i, item in enumerate(node) if item.get("role") == "assistant")
        node = node[step]
    return node, path[-1]


def damage(kind, relative, path, wrong):
    """The edit that applies `kind` of damage to one claim of one record."""
    def change(payload, run, checkout, row):
        record = RECORDS[relative](run, trial_of(run))
        if kind == "record-deleted":
            record.unlink()
            return
        if kind == "unreadable":
            record.write_bytes(b"[")
            return

        def edit_document(document):
            if path == (JOB_EVALS_KEY,):
                (key,) = document["stats"]["evals"]
                container, leaf = document["stats"]["evals"], key
                value = container.pop(key)
                if kind == "wrong-value":
                    container[wrong] = value
                return
            if path == (MODEL_USAGE_KEY,):
                container, leaf = document["agent_result"], "model_usage"
                usage = container[leaf]
                (key,) = usage
                value = usage.pop(key)
                if kind == "wrong-value":
                    usage[wrong] = value
                return
            container, leaf = resolve(document, path)
            if kind == "wrong-value":
                container[leaf] = wrong
            else:
                del container[leaf]

        if record.suffix == ".jsonl":
            events = [json.loads(line) for line in record.read_text().splitlines()]
            for event in events:
                holder, leaf = event, None
                try:
                    holder, leaf = resolve(event, path)
                    holder[leaf]
                except (KeyError, IndexError, TypeError):
                    continue
                if kind == "wrong-value":
                    holder[leaf] = wrong
                else:
                    del holder[leaf]
                break
            else:
                raise AssertionError(f"no event carries {path}")
            record.write_text("".join(json.dumps(event) + "\n" for event in events))
        else:
            edit_json(record, edit_document)
    return change


# --- The capture that passes, and the damage that must count -------------------------------------


def _atif_and_score_agree_on_another_model(payload, run, checkout, row):
    """The trace and the score's embedded trace consistently name another model."""
    trace = json.loads((run / "trajectory.json").read_text())
    trace["agent"]["model_name"] = WRONG
    for step in trace["steps"]:
        if step.get("model_name"):
            step["model_name"] = WRONG
    (run / "trajectory.json").write_text(json.dumps(trace))
    edit_json(run / "score.json", lambda document: document.update(trace=trace))


# Each pair is one outcome through the production verifier and report: the claim is damaged in one record and
# every other record, including the driver's original responses, stays consistent with what the record says.
MINI_THROUGH_THE_VERIFIER = [
    pytest.param(damage("wrong-value", "result.json", ("agent_info", "model_info", "name"), "converse/other-model"),
                 id="agent-info-model"),
    pytest.param(damage("wrong-value", "mini native", ("info", "config", "model", "model_name"), WRONG),
                 id="native-model"),
    pytest.param(_atif_and_score_agree_on_another_model, id="atif-and-score"),
    pytest.param(damage("wrong-value", "config.json", ("agent", "model_name"), WRONG), id="trial-config-model"),
    pytest.param(damage("unreadable", "config.json", (), None), id="trial-config-unreadable"),
    pytest.param(damage("record-deleted", "config.json", (), None), id="trial-config-deleted"),
    pytest.param(damage("record-deleted", "lock.json", (), None), id="trial-lock-deleted"),
    pytest.param(damage("record-deleted", "job config.json", (), None), id="job-config-deleted"),
    pytest.param(damage("record-deleted", "job lock.json", (), None), id="job-lock-deleted"),
    pytest.param(damage("field-deleted", "result.json", ("agent_info", "model_info", "name"), None),
                 id="agent-info-model-deleted"),
    pytest.param(damage("field-deleted", "mini native", ("messages", FIRST_ASSISTANT, "extra", "response", "model"), None),
                 id="native-response-model-deleted"),
    pytest.param(damage("wrong-value", "job result.json", (JOB_EVALS_KEY,), "mini-swe-agent__converse/other-model__adhoc"),
                 id="job-tally-key"),
    pytest.param(damage("wrong-value", "agent trajectory.json", ("agent", "model_name"), WRONG), id="agent-trajectory-model"),
]


CLAUDE_THROUGH_THE_VERIFIER = [
    pytest.param(damage("wrong-value", "claude session", ("message", "model"), "claude-other-4-6"), id="native-model"),
    pytest.param(damage("wrong-value", "result.json", ("agent_info", "model_info", "name"), "us.anthropic.claude-other-4-6"),
                 id="agent-info-model"),
    pytest.param(damage("wrong-value", "trajectory.json", ("agent", "model_name"), "claude-other-4-6"), id="atif-model"),
    pytest.param(damage("record-deleted", "claude session", (), None), id="native-deleted"),
]


# --- The driver's own launch request names the plan's task and model --------------------------------

def _with_launch_request(**arguments):
    """The baseline capture, and one launch_task request frame for the run, as the recorder writes it.

    The frame is the real one that tests/data/nonstart/environment-start/evidence retains (a registered
    row's launch request), re-keyed to this row and changed as the case says."""
    frames = [json.loads(line) for line in
              (PROJECT / "tests/data/nonstart/environment-start/evidence/mcp-stdio.jsonl").read_text().splitlines()]
    real = next(frame for frame in frames if frame.get("direction") == "client_to_server_sent"
                and (frame["message"].get("params") or {}).get("name") == "launch_task")

    # The recorder writes three frames for one request: it before the send, it after the send, and the response.
    before = next(frame for frame in frames if frame.get("direction") == "client_to_server" and frame["message"] == real["message"])
    response = next(frame for frame in frames if frame.get("direction") == "server_to_client"
                    and frame["message"].get("id") == real["message"]["id"] and frame.get("trial") == real.get("trial"))

    def change(payload, run, checkout, row):
        completed()(payload, run, checkout, row)
        exchange = []
        for original in (before, real, response):
            frame = json.loads(json.dumps(original))
            frame["trial"], frame["message"]["id"] = "launch-probe", 900
            if frame["direction"] != "server_to_client":
                frame["message"]["params"]["arguments"].update(
                    {"task_id": row["task_id"], "model": row["model"], "run_id": row["run_id"]}, **arguments)
            exchange.append(frame)
        with (payload / "evidence" / "mcp-stdio.jsonl").open("a") as stream:
            stream.write("".join(json.dumps(frame) + "\n" for frame in exchange))
    return change


# --- The driver's exit status and its registered case must agree ----------------------------------

def _status(value):
    def change(payload, run, checkout, row):
        (payload / "pytest.exit").write_text(f"{value}\n")
    return change


def _case(children):
    def change(payload, run, checkout, row):
        (payload / "junit.xml").write_text(
            f'<testsuite><testcase name="{row["driver"]["node"]}[{row["row_id"]}]">{children}</testcase></testsuite>')
    return change


def both(*edits):
    def change(payload, run, checkout, row):
        for edit in edits:
            edit(payload, run, checkout, row)
    return change


# --- The table covers exactly the registered rows -------------------------------------------------------------

def test_every_agent_and_model_of_the_plan_has_a_table_entry():
    from mcp_adapter.capture_identity import NAMES

    assert PLAN_PAIRS <= NAMES.keys(), "the verifier must still cover every registered model"


# --- No real capture of the repository fails the closed list --------------------------------------

def _real_captures():
    runs = []
    for run in sorted(EVIDENCE.glob("captures*/mcp-*")):
        launch = json.loads((run / "launch.json").read_text()) if (run / "launch.json").is_file() else None
        if launch is None:
            continue
        agent = launch.get("agent", "mini-swe-agent")
        if (agent, launch["model"]) in PLAN_PAIRS:
            runs.append(pytest.param(run, agent, launch, id=run.parent.name + "/" + run.name[:12]))
    return runs
