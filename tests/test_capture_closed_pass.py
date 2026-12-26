"""Check completed Mini captures and the census tables for every registered model.

Damaged Claude Code sessions are tested only on complete recordings, which are not in this package:
the exported sessions omit events that later events name as parents.
"""

from __future__ import annotations

import json

import pytest

from tests.capture_archive_rows import (
    PLAN, PROJECT, write_original_responses,
)
from tests.test_capture_exclusions import COUNTED, edit_json, expect, observe, trial_of

PASSED = ("capture-pass", 0, 60, 0.04870291)
WRONG = "bedrock/converse/other-model"
PLAN_ROWS = json.loads(PLAN.read_text())["rows"]
PLAN_PAIRS = {(row["agent"], row["model"]) for row in PLAN_ROWS}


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


# --- Where each claim sits ------------------------------------------------------------------------

RECORDS = {
    "result.json": lambda run, trial: trial / "result.json",
    "config.json": lambda run, trial: trial / "config.json",
    "lock.json": lambda run, trial: trial / "lock.json",
    "job config.json": lambda run, trial: run / "harbor" / "config.json",
    "job lock.json": lambda run, trial: run / "harbor" / "lock.json",
    "job result.json": lambda run, trial: run / "harbor" / "result.json",
    "agent trajectory.json": lambda run, trial: trial / "agent" / "trajectory.json",
    "mini native": lambda run, trial: trial / "agent" / "mini-swe-agent.trajectory.json",
}
FIRST_ASSISTANT = "first-assistant"
JOB_EVALS_KEY = "job-evals-key"


def resolve(document, path):
    """The container and key that `path` names in `document`, with the markers turned into indices."""
    node = document
    for step in path[:-1]:
        if step == FIRST_ASSISTANT:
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
            container, leaf = resolve(document, path)
            if kind == "wrong-value":
                container[leaf] = wrong
            else:
                del container[leaf]

        edit_json(record, edit_document)
    return change


def _atif_and_score_agree_on_another_model(payload, run, checkout, row):
    """The trace and the score's embedded trace consistently name another model."""
    trace = json.loads((run / "trajectory.json").read_text())
    trace["agent"]["model_name"] = WRONG
    for step in trace["steps"]:
        if step.get("model_name"):
            step["model_name"] = WRONG
    (run / "trajectory.json").write_text(json.dumps(trace))
    edit_json(run / "score.json", lambda document: document.update(trace=trace))


# Each entry damages one claim in one record, except atif-and-score, which changes the trace in
# trajectory.json and in score.json together.
MINI_THROUGH_THE_VERIFIER = [
    pytest.param(damage("wrong-value", "result.json", ("agent_info", "model_info", "name"), "converse/other-model"),
                 "result.json: agent_info.model_info.name", id="agent-info-model"),
    pytest.param(damage("wrong-value", "mini native", ("info", "config", "model", "model_name"), WRONG),
                 "info.config.model.model_name", id="native-model"),
    pytest.param(_atif_and_score_agree_on_another_model, "trajectory.json: agent.model_name", id="atif-and-score"),
    pytest.param(damage("wrong-value", "config.json", ("agent", "model_name"), WRONG), "config.json: agent.model_name", id="trial-config-model"),
    pytest.param(damage("unreadable", "config.json", (), None), "config.json: the record cannot be read", id="trial-config-unreadable"),
    pytest.param(damage("record-deleted", "config.json", (), None), "/config.json: the file is missing", id="trial-config-deleted"),
    pytest.param(damage("record-deleted", "lock.json", (), None), "/lock.json: the file is missing", id="trial-lock-deleted"),
    pytest.param(damage("record-deleted", "job config.json", (), None), "harbor/config.json: the file is missing", id="job-config-deleted"),
    pytest.param(damage("record-deleted", "job lock.json", (), None), "harbor/lock.json: the file is missing", id="job-lock-deleted"),
    pytest.param(damage("field-deleted", "result.json", ("agent_info", "model_info", "name"), None),
                 "agent_info.model_info.name", id="agent-info-model-deleted"),
    pytest.param(damage("field-deleted", "mini native", ("messages", FIRST_ASSISTANT, "extra", "response", "model"), None),
                 "lacks extra.response.model", id="native-response-model-deleted"),
    pytest.param(damage("wrong-value", "job result.json", (JOB_EVALS_KEY,), "mini-swe-agent__converse/other-model__adhoc"),
                 "stats.evals.mini-swe-agent__converse/other-model", id="job-tally-key"),
    pytest.param(damage("wrong-value", "agent trajectory.json", ("agent", "model_name"), WRONG), "agent/trajectory.json: agent.model_name", id="agent-trajectory-model"),
]


# --- Helper: add a launch_task request of the driver to the transcript -----------------------------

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


# --- Helpers: set the driver's exit status and its JUnit case --------------------------------------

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


def test_a_complete_mini_capture_of_the_registered_row_passes(tmp_path):
    observed = observe(tmp_path, change=completed(), bind_original=False)
    assert observed["result"][:3] == PASSED[:3], observed["reason"]
    assert observed["reason"] == ""


def test_a_contradictory_trial_config_is_a_counted_failure_even_when_it_names_the_planned_model(tmp_path):
    """The independent config.json must equal the result's own configuration, not only name the model."""
    def change(payload, run, checkout, row):
        edit_json(trial_of(run) / "config.json", lambda d: d["agent"]["kwargs"].update(cost_limit="9.0"))
    observed = observe(tmp_path, change=completed(change), bind_original=False)
    expect(observed, COUNTED)
    assert "config.json" in observed["reason"]


@pytest.mark.parametrize("edit,reason", MINI_THROUGH_THE_VERIFIER)
def test_a_damaged_mini_capture_is_a_counted_failure_through_the_verifier(tmp_path, edit, reason):
    observed = observe(tmp_path, change=completed(edit), bind_original=False)
    expect(observed, COUNTED)
    assert reason in observed["reason"], observed["reason"]


@pytest.mark.parametrize("field,value", [("model", WRONG), ("task_id", "other-task")])
def test_a_launch_request_that_names_another_task_or_model_is_a_counted_failure(tmp_path, field, value):
    observed = observe(tmp_path, change=_with_launch_request(**{field: value}), bind_original=False)
    expect(observed, COUNTED)
    assert "mcp-stdio.jsonl" in observed["reason"] and field in observed["reason"], observed["reason"]


def test_a_launch_request_that_names_the_planned_task_and_model_passes(tmp_path):
    observed = observe(tmp_path, change=_with_launch_request(), bind_original=False)
    assert observed["result"][:3] == PASSED[:3], observed["reason"]


def test_a_task_checksum_that_is_not_the_retained_task_is_a_counted_failure(tmp_path):
    def change(payload, run, checkout, row):
        edit_json(trial_of(run) / "lock.json", lambda d: d["task"].update(digest="sha256:" + "0" * 64))
    observed = observe(tmp_path, change=completed(change), bind_original=False)
    expect(observed, COUNTED)
    assert "lock.json" in observed["reason"] and "digest" in observed["reason"]


@pytest.mark.parametrize("name,edit", [
    ("exit-zero-beside-a-failed-case", both(_status(0), _case("<failure/>"))),
    ("exit-zero-beside-an-errored-case", both(_status(0), _case("<error/>"))),
    ("exit-one-beside-a-passed-case", _status(1)),
    ("junit-deleted", lambda payload, run, checkout, row: (payload / "junit.xml").unlink()),
])
def test_an_exit_status_that_contradicts_the_registered_case_is_a_counted_failure(tmp_path, name, edit):
    observed = observe(tmp_path, change=completed(edit), bind_original=False)
    expect(observed, COUNTED)
    assert "pytest.exit" in observed["reason"] or "junit.xml" in observed["reason"], observed["reason"]
