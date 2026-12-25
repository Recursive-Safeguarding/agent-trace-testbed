"""Archives whose evidence is damaged or contradictory.

Every case drives the production verifier and report CLIs through tests/test_capture_exclusions.observe, as the
other capture tests do, and expects capture-fail naming the record and the leaf.
"""

from __future__ import annotations

import json

import pytest

from tests.capture_archive_rows import PROJECT
from tests.test_capture_closed_pass import (
    CLAUDE_CAPTURE, FIRST_CLAUDE_SUM_ROW, PASSED, completed,
)
from tests.test_capture_exclusions import COUNTED, edit_json, expect, observe, trial_of

DATA = PROJECT / "tests" / "data" / "nonstart"
OPUS = "us.anthropic.claude-opus-9-9"


def after_records(edit):
    """The registered case passes and the driver's records are written from the capture as it stands; then `edit`
    changes the archive, so that only the changed leaf differs from a capture that passes."""
    base = completed()

    def change(payload, run, checkout, row):
        base(payload, run, checkout, row)
        edit(payload, run, checkout, row)
    return change


def driver(tmp_path, edit):
    """`edit` changes the driver's own records or transcript, after they were written."""
    return observe(tmp_path, change=after_records(edit), bind_original=False)


def mini(tmp_path, edit):
    """`edit` changes the run folder; the driver's records and responses are then written from it."""
    return observe(tmp_path, change=completed(edit), bind_original=False)


def claude(tmp_path, edit):
    return observe(tmp_path, FIRST_CLAUDE_SUM_ROW, capture=CLAUDE_CAPTURE, change=completed(edit), bind_original=False)


def passes(observed):
    assert observed["result"][:3] == PASSED[:3], observed["reason"]


# --- the driver's records and the launch response name the model, the task and the agent --------------

def edit_launch_response(change):
    """The launch_task response, in the transcript and in each driver record that holds it."""
    def edit(payload, run, checkout, row):
        def apply(structured):
            change(structured)

        transcript = payload / "evidence" / "mcp-stdio.jsonl"
        frames = [json.loads(line) for line in transcript.read_text().splitlines()]
        for frame in frames:
            result = frame["message"].get("result") or {}
            structured = result.get("structuredContent") or {}
            if structured.get("run_id") == row["run_id"] and "provider_route" in structured:
                apply(structured)
                result["content"][0]["text"] = json.dumps(structured, indent=2)
        transcript.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
    return edit


def edit_record(name, change):
    def edit(payload, run, checkout, row):
        edit_json(payload / "evidence" / name, change)
    return edit


def trial_edit(change):
    """Change the trial's record, and its launch response's text with its structured content, as a forger who keeps
    the two renderings of one response consistent would."""
    def consistent(trial):
        change(trial)
        response = trial["launch_response"]
        response["content"][0]["text"] = json.dumps(response["structuredContent"], indent=2)

    def edit(payload, run, checkout, row):
        edit_json(payload / "evidence" / "trial-01.json", consistent)
        edit_json(payload / "evidence" / "results.json", lambda document: consistent(document["trials"][0]))
    return edit


# --- the copies of the agent's model, name and version ----------------------------------------------

def put_in_every_config_record(path, value):
    """Set agent.<path> in the result's config, config.json, lock.json, the job config and the job lock, as one
    consistent change."""
    def edit(payload, run, checkout, row):
        trial = trial_of(run)

        def put(document, location):
            node = document
            for step in location[:-1]:
                node = node[step]
            node[location[-1]] = value
        for record, location in ((trial / "result.json", ("config", "agent") + path),
                                 (trial / "config.json", ("agent",) + path),
                                 (trial / "lock.json", ("agent",) + path),
                                 (run / "harbor" / "config.json", ("agents", 0) + path),
                                 (run / "harbor" / "lock.json", ("trials", 0, "agent") + path)):
            edit_json(record, lambda document: put(document, location))
    return edit


# --- a listed Claude Code claim is required ---------------------------------------------------------

def _strip(node, names):
    removed = 0
    if isinstance(node, dict):
        for name in list(node):
            if name in names:
                del node[name]
                removed += 1
            else:
                removed += _strip(node[name], names)
    elif isinstance(node, list):
        for item in node:
            removed += _strip(item, names)
    return removed


# --- a completed launch beside a recorded failed launch -----------------------------------------------

def test_a_launch_error_record_beside_a_completed_launch_is_a_counted_failure(tmp_path):
    def edit(payload, run, checkout, row):
        (run / "launch_error.json").write_text(json.dumps({
            "run_id": row["run_id"], "task_id": row["task_id"], "model": row["model"], "error_type": "TrialFailedError",
            "message": "Harbor launch failed", "observed_at": "2026-11-11T00:00:00Z", "written_by": "launch_task"}))
    observed = mini(tmp_path, edit)
    expect(observed, COUNTED)
    assert "launch_error.json" in observed["reason"], observed["reason"]


# --- The file list is closed, and a record is read as the json module reads its bytes ------------------------

def test_a_file_on_no_list_is_a_counted_failure_that_names_it(tmp_path):
    def edit(payload, run, checkout, row):
        (payload / "notes.txt").write_text("not part of any capture archive\n")
    observed = mini(tmp_path, edit)
    expect(observed, COUNTED)
    assert "notes.txt" in observed["reason"], observed["reason"]


def test_a_file_on_no_list_inside_the_run_folder_is_a_counted_failure_that_names_it(tmp_path):
    def edit(payload, run, checkout, row):
        (trial_of(run) / "agent" / "extra-record.json").write_text("{}")
    observed = mini(tmp_path, edit)
    expect(observed, COUNTED)
    assert "extra-record.json" in observed["reason"], observed["reason"]


def test_a_record_with_a_duplicate_key_is_a_counted_failure(tmp_path):
    """Two parsers can disagree on which of two values counts (RFC 8259, section 4)."""
    def edit(payload, run, checkout, row):
        launch = (run / "launch.json").read_text()
        (run / "launch.json").write_text(launch.rstrip().removesuffix("}") + ', "model": "' + row["model"] + '"}')
    observed = mini(tmp_path, edit)
    expect(observed, COUNTED)
    assert "launch.json" in observed["reason"] and "duplicate" in observed["reason"], observed["reason"]


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_a_record_with_a_constant_that_json_leaves_undefined_is_a_counted_failure(tmp_path, constant):
    def edit(payload, run, checkout, row):
        (run / "images.json").write_text('{"agent": {"image": "hb__x"}, "unreadable": ' + constant + "}")
    observed = mini(tmp_path, edit)
    expect(observed, COUNTED)
    assert "images.json" in observed["reason"], observed["reason"]


def test_an_atif_file_that_harbors_own_validator_refuses_is_a_counted_failure(tmp_path):
    """Harbor 0.25.0's trajectory validator runs on every ATIF file of the archive. Here only the validator
    objects: a system step that lost its `source` carries no token of the vocabulary, and nothing else reads the
    file (agent/trajectory.harbor.json is Harbor's stock conversion, which no other check of the verifier reads)."""
    def edit(payload, run, checkout, row):
        def change(document):
            del document["steps"][0]["source"]
        edit_json(trial_of(run) / "agent" / "trajectory.harbor.json", change)
    observed = mini(tmp_path, edit)
    expect(observed, COUNTED)
    assert "trajectory.harbor.json" in observed["reason"] and "validator" in observed["reason"], observed["reason"]


# --- what the agent thinks, asks for and reads is content, wherever its log repeats it ---------------

# "oracle" is an ordinary word, and also the name of an agent in Harbor's registry.
THOUGHT = "There is no oracle that could tell me the expected result."
OWN_WORDS = {
    "thought": ("assistant", ("thinking_blocks",), [{"type": "thinking", "thinking": THOUGHT}]),
    "thought as Bedrock gives it": ("assistant", ("provider_specific_fields",),
                                    {"reasoningContentBlocks": [{"reasoningText": {"text": THOUGHT}}]}),
    "thought in the answer": ("assistant", ("extra", "response", "choices", 0, "message", "reasoning_content"), THOUGHT),
    "thought block in the answer": ("assistant", ("extra", "response", "choices", 0, "message", "thinking_blocks"),
                                    [{"type": "thinking", "thinking": THOUGHT}]),
    "thought as Bedrock gives it in the answer": (
        "assistant", ("extra", "response", "choices", 0, "message", "provider_specific_fields"),
        {"reasoningContentBlocks": [{"reasoningText": {"text": THOUGHT}}]}),
    "text of the answer": ("assistant", ("extra", "response", "choices", 0, "message", "content"), THOUGHT),
    "command in the answer": ("assistant", ("extra", "response", "choices", 0, "message", "tool_calls", 0, "function", "arguments"),
                              json.dumps({"command": f"echo '{THOUGHT}'"})),
    "output of a command": ("tool", ("extra", "raw_output"), THOUGHT),
}


def edit_native_message(role, path, value):
    def change(record):
        node = next(message for message in record["messages"] if message["role"] == role)
        for step in path[:-1]:
            node = node[step] if isinstance(step, int) else node.setdefault(step, {})
        node[path[-1]] = value

    def edit(payload, run, checkout, row):
        edit_json(trial_of(run) / "agent" / "mini-swe-agent.trajectory.json", change)
    return edit


@pytest.mark.parametrize("place", OWN_WORDS)
def test_an_agents_name_used_as_a_word_in_the_agents_own_text_does_not_fail_the_run(tmp_path, place):
    passes(mini(tmp_path, edit_native_message(*OWN_WORDS[place])))


def test_an_agents_name_in_a_field_that_is_not_the_agents_text_still_fails_the_run(tmp_path):
    observed = mini(tmp_path, edit_native_message("assistant", ("extra", "response", "system_fingerprint"), "oracle"))
    expect(observed, COUNTED)
    assert "system_fingerprint" in observed["reason"]
