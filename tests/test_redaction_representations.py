"""A launch's token is gone from every retained file, however the file spelled it.

The launch knows one secret, the Bedrock bearer token, and removes it from
everything it retains. These cases write the token in the spellings that the
retained formats allow (literal text, a JSON string with one escaped character,
every character escaped, an escaped slash) into each place the package keeps
data: the job folder's JSON and JSONL files, a stream-JSON text file, a plain
log, and the recorded MCP transcript. The encoders are written here and share
nothing with the code under test. After the scrub, what a JSON parser recovers
from each retained file must hold no token.

A console log can break a long line, and the token in it, at its width; the token
is then removed from a text file across the line ends.

Re-encodings that change the characters of the secret (base64, percent-encoding,
a prefix) are outside the redaction and are stated as such in mcp_adapter/README.md.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path
import stat

from mcp import Client
import pytest

from mcp_adapter.errors import TrialFailedError
from mcp_adapter.recording import recorded_stdio
from mcp_adapter.run_evidence import (
    _launch_error_record,
    _primary_cause,
    _scrub_file,
    _scrub_job_files,
    _write_json,
)

PROJECT = Path(__file__).resolve().parents[1]
# Synthetic: the shape of a generated bearer token, with the characters
# (+ / = -) that some serialisers escape. It is not a credential.
SHAPED_BEARER = "bedrock-api-key-ZmFrZS90b2tlbi9mb3IvdGVzdHMr+c3ludGhldGljZmFrZQ=="
REDACTED_RECORD = {"[REDACTED]": ["prefix [REDACTED] suffix", 1, True, None]}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def literal(text: str) -> str:
    return text


def one_character_escaped(text: str) -> str:
    return text[:4] + f"\\u{ord(text[4]):04x}" + text[5:]


def every_character_escaped(text: str) -> str:
    return "".join(f"\\u{ord(character):04x}" for character in text)


def slash_escaped(text: str) -> str:
    return text.replace("/", "\\/")


FORMS = [literal, one_character_escaped, every_character_escaped, slash_escaped]
FORM_IDS = [form.__name__ for form in FORMS]


def raw_record(form) -> str:
    """REDACTED_RECORD with the token in key and value, spelled by `form`."""
    return '{"%s": ["prefix %s suffix", 1, true, null]}' % (form(SHAPED_BEARER), form(SHAPED_BEARER))


@pytest.mark.parametrize("form", FORMS, ids=FORM_IDS)
def test_no_retained_job_file_gives_the_token_back_to_a_json_parser(tmp_path, form):
    job = tmp_path / "job"
    agent = job / "trial" / "agent"
    agent.mkdir(parents=True)
    (job / "result.json").write_text(raw_record(form))
    (agent / "native.json").write_text(raw_record(form))
    (agent / "session.jsonl").write_text(
        "\n".join([raw_record(literal), raw_record(form), raw_record(form)]) + "\n")
    # Harbor tees Claude Code's stream-JSON events into a .txt file.
    (agent / "stream.txt").write_text(
        "not an event: " + SHAPED_BEARER + "\n" + raw_record(form) + "\n")
    (job / "job.log").write_text(f"launch failed for bearer {SHAPED_BEARER}\n")

    _scrub_job_files(job, [SHAPED_BEARER])

    assert json.loads((job / "result.json").read_text()) == REDACTED_RECORD
    assert json.loads((agent / "native.json").read_text()) == REDACTED_RECORD
    lines = (agent / "session.jsonl").read_text().splitlines()
    assert [json.loads(line) for line in lines] == [REDACTED_RECORD] * 3
    stream = (agent / "stream.txt").read_text().splitlines()
    assert stream[0] == "not an event: [REDACTED]"
    assert json.loads(stream[1]) == REDACTED_RECORD
    assert (job / "job.log").read_text() == "launch failed for bearer [REDACTED]\n"
    for path in job.rglob("*"):
        if path.is_file():
            assert SHAPED_BEARER not in path.read_text(), path


def test_a_case_variant_that_literal_redaction_leaves_does_not_fail_retention(tmp_path):
    retained = tmp_path / "record.json"
    retained.write_text('{"token": "abc"}\n')

    _scrub_job_files(tmp_path, ["AbC"])

    assert retained.read_text() == '{"token": "abc"}\n'


def test_an_unreadable_file_fails_the_launch_rather_than_keeping_the_token(tmp_path):
    missing = tmp_path / "missing.json"

    with pytest.raises(OSError):
        _scrub_file(missing, [SHAPED_BEARER])


def test_a_pretty_printed_json_document_in_a_text_file_loses_an_escaped_token(tmp_path):
    retained = tmp_path / "record.txt"
    retained.write_text('{\n  "token": "bedrock\\u002fsecret"\n}\n')
    _scrub_file(retained, ["bedrock/secret"])

    assert "bedrock" not in retained.read_text()
    assert "bedrock\\u002fsecret" not in retained.read_text()
    assert "REDACTED" in retained.read_text()


def broken_over_lines(text: str, first: int, width: int, line_end: str) -> str:
    """The text as a console of this width shows it, when `first` characters still fit on the line it begins on."""
    return line_end.join([text[:first], *(text[at:at + width] for at in range(first, len(text), width))])


@pytest.mark.parametrize("line_end", ["\n", "\r\n"], ids=["LF", "CRLF"])
@pytest.mark.parametrize(("first", "width"), [(55, 80), (16, 80), (39, 20), (1, 7), (1, 1)])
def test_a_console_log_that_breaks_the_token_over_lines_loses_all_of_it(tmp_path, first, width, line_end):
    console = tmp_path / "mini-swe-agent.txt"
    shown = broken_over_lines(SHAPED_BEARER, first, width, line_end)
    console.write_text(f"LANG=C{line_end}AWS_BEARER_TOKEN_BEDROCK={shown}{line_end}HOME=/home/task{line_end}", newline="")

    _scrub_job_files(tmp_path, [SHAPED_BEARER])

    with open(console, newline="") as kept:
        assert kept.read() == f"LANG=C{line_end}AWS_BEARER_TOKEN_BEDROCK=[REDACTED]{line_end}HOME=/home/task{line_end}"


@pytest.mark.parametrize("text", [
    broken_over_lines(SHAPED_BEARER[:-1], 30, 20, "\n") + "\nand more\n",
    SHAPED_BEARER[:40] + "\n\n" + SHAPED_BEARER[40:] + "\n",
    SHAPED_BEARER[:40] + " " + SHAPED_BEARER[40:] + "\n",
    broken_over_lines(SHAPED_BEARER.swapcase(), 30, 20, "\n") + "\n",
], ids=["one character short", "an empty line in between", "a space in between", "other letters"])
def test_a_text_that_only_looks_like_the_broken_token_stays_as_it_is(tmp_path, text):
    console = tmp_path / "mini-swe-agent.txt"
    console.write_text(text)

    _scrub_job_files(tmp_path, [SHAPED_BEARER])

    assert console.read_text() == text


def test_a_claude_console_starting_with_json_keeps_the_event_stream(tmp_path):
    console = tmp_path / "claude-code.txt"
    first = '{"type":"system","subtype":"init","model":"global.anthropic.claude-haiku-5-5"}'
    final = '{"type":"result","result":"ready"}'
    console.write_text(f"{first}\nwarning: {SHAPED_BEARER}\n{raw_record(every_character_escaped)}\n{final}\n")

    _scrub_job_files(tmp_path, [SHAPED_BEARER])

    assert console.read_text().splitlines() == [
        first, "warning: [REDACTED]", json.dumps(REDACTED_RECORD, sort_keys=True), final,
    ]


def test_a_notice_of_claude_code_with_a_record_behind_it_keeps_the_event_stream(tmp_path):
    """Claude Code 2.1.336 prints the first notice below for a model that is newer than itself."""
    console = tmp_path / "claude-code.txt"
    first = '{"type":"system","subtype":"init","model":"global.anthropic.claude-opus-5-6"}'
    notice = '[claude-code:unrecognized_model] {"model":"global.anthropic.claude-opus-5-6","query_source":"sdk"}'
    final = '{"type":"result","result":"ready"}'
    escaped = f"[claude-code:unrecognized_model] {raw_record(every_character_escaped)}"
    console.write_text(f"{first}\n{notice}\n{escaped}\n{final}\n")

    _scrub_job_files(tmp_path, [SHAPED_BEARER])

    assert console.read_text().splitlines() == [
        first, notice, "[claude-code:unrecognized_model] " + json.dumps(REDACTED_RECORD, sort_keys=True), final,
    ]


@pytest.mark.parametrize("line", [
    '[claude-code:unrecognized_model] {"model":"bedrock\\/secret"', '[claude-code:other] bedrock\\/secret', '["bedrock\\/secret"',
], ids=["cut off", "no record", "no notice"])
def test_a_bracketed_console_line_that_cannot_be_read_is_still_withheld(tmp_path, line):
    console = tmp_path / "claude-code.txt"
    text = f'{{"type":"system"}}\n{line}\n'
    console.write_text(text)

    _scrub_job_files(tmp_path, ["bedrock/secret"])

    first, marker = console.read_text().splitlines()
    assert first == '{"type":"system"}'
    assert json.loads(marker) == withheld(line, "console event cannot be decoded or redacted")


def test_json_looking_text_with_repeated_members_is_withheld_not_left_escaped(tmp_path):
    retained = tmp_path / "record.txt"
    ambiguous = '{"x":"bedrock\\/secret","x":"bedrock\\/secret"}'
    retained.write_text(ambiguous)

    _scrub_job_files(tmp_path, ["bedrock/secret"])

    assert json.loads(retained.read_text()) == withheld(ambiguous, "not decodable as JSON")


def test_a_one_record_jsonl_file_stays_on_one_line_after_redaction(tmp_path):
    retained = tmp_path / "record.jsonl"
    retained.write_text(raw_record(every_character_escaped) + "\n")

    _scrub_file(retained, [SHAPED_BEARER])

    lines = retained.read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == REDACTED_RECORD


@pytest.mark.parametrize("form", FORMS, ids=FORM_IDS)
def test_a_decoded_record_loses_the_token_in_keys_and_values_whatever_its_json_spelling(
    tmp_path, form,
):
    """The record writers see decoded strings, so the spelling in the source is gone."""
    decoded = json.loads(raw_record(form))
    path = tmp_path / "record.json"

    returned = _write_json(path, decoded, secrets=[SHAPED_BEARER])

    assert returned == REDACTED_RECORD
    assert json.loads(path.read_text()) == REDACTED_RECORD


@pytest.mark.parametrize("name", ["result.json", "events.jsonl", "job.log"])
def test_a_scrubbed_file_keeps_its_mode(tmp_path, name):
    """A scrubbed file is replaced by a new file; the permission bits of the original stay."""
    job = tmp_path / "job"
    job.mkdir()
    retained = job / name
    retained.write_text(raw_record(literal) + "\n")
    retained.chmod(0o640)

    _scrub_job_files(job, [SHAPED_BEARER])

    assert SHAPED_BEARER not in retained.read_text()
    assert stat.S_IMODE(retained.stat().st_mode) == 0o640


def withheld(text: str, reason: str) -> dict:
    raw = text.encode()
    return {"withheld": reason, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def test_a_json_file_without_the_token_keeps_its_bytes(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    untouched = '{"a":1,\n  "b":  [1, 2.50, "\\u00e9"],"c": {}}\n'
    (job / "result.json").write_text(untouched)
    (job / "events.jsonl").write_text('{"a":1}\n\n{ "b" : 2 }\n')

    _scrub_job_files(job, [SHAPED_BEARER])

    assert (job / "result.json").read_text() == untouched
    assert (job / "events.jsonl").read_text() == '{"a":1}\n\n{ "b" : 2 }\n'


def test_a_jsonl_line_that_cannot_be_decoded_is_withheld_with_its_length_and_digest(tmp_path):
    """A truncated tail may hide the token behind an escape that is cut short."""
    job = tmp_path / "job"
    job.mkdir()
    truncated = '{"command": "' + every_character_escaped(SHAPED_BEARER)[:60]
    path = job / "session.jsonl"
    path.write_text(raw_record(literal) + "\n" + truncated)

    _scrub_job_files(job, [SHAPED_BEARER])

    first, second = path.read_text().split("\n")
    assert json.loads(first) == REDACTED_RECORD
    assert json.loads(second) == withheld(truncated, "not decodable as JSON")
    assert truncated[:20] not in path.read_text()


def test_a_json_document_that_cannot_be_decoded_is_withheld_whole(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    truncated = '{"command": "' + every_character_escaped(SHAPED_BEARER)[:60]
    (job / "native.json").write_text(truncated)

    _scrub_job_files(job, [SHAPED_BEARER])

    assert json.loads((job / "native.json").read_text()) == withheld(
        truncated, "not decodable as JSON")


def test_a_json_object_with_repeated_member_names_cannot_hide_the_token_in_the_dropped_one(
    tmp_path,
):
    """A parser keeps the last member, so the first one must not survive in the bytes."""
    job = tmp_path / "job"
    job.mkdir()
    ambiguous = '{"note": "%s", "note": "clean"}' % every_character_escaped(SHAPED_BEARER)
    (job / "result.json").write_text(ambiguous)

    _scrub_job_files(job, [SHAPED_BEARER])

    assert json.loads((job / "result.json").read_text()) == withheld(
        ambiguous, "not decodable as JSON")


def test_a_json_object_whose_keys_would_merge_is_withheld_not_rewritten(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    colliding = '{"%s": 1, "[REDACTED]": 2}' % every_character_escaped(SHAPED_BEARER)
    (job / "result.json").write_text(colliding)

    _scrub_job_files(job, [SHAPED_BEARER])

    assert json.loads((job / "result.json").read_text()) == withheld(
        colliding, "redaction would merge keys")


def test_a_json_file_nested_too_deeply_to_decode_is_withheld_not_a_crash(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    deep = "[" * 100_000 + "]" * 100_000
    (job / "result.json").write_text(deep)

    _scrub_job_files(job, [SHAPED_BEARER])

    assert json.loads((job / "result.json").read_text()) == withheld(
        deep, "not decodable as JSON")


def test_the_scrub_leaves_a_planted_link_and_its_target_alone(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text(raw_record(literal))
    (job / "link.json").symlink_to(outside)

    _scrub_job_files(job, [SHAPED_BEARER])

    assert outside.read_text() == raw_record(literal)
    assert (job / "link.json").is_symlink()


def test_the_scrub_replaces_a_file_instead_of_writing_through_a_hardlink(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(raw_record(literal))
    os.link(elsewhere, job / "result.json")

    _scrub_file(job / "result.json", [SHAPED_BEARER])

    assert json.loads((job / "result.json").read_text()) == REDACTED_RECORD
    assert elsewhere.read_text() == raw_record(literal)


@pytest.mark.parametrize("order", list(itertools.permutations(["abc", "abcdef", "abcdefgh"])))
def test_the_result_does_not_depend_on_the_order_of_overlapping_secrets(tmp_path, order):
    secrets = list(order)
    record = {"note": "a abcdefgh b abcdef c abc d"}

    returned = _write_json(tmp_path / "record.json", record, secrets=secrets)
    error = TrialFailedError("RuntimeError", "failed with abcdef")
    launch_error = _launch_error_record("mcp-" + "0" * 32, RuntimeError("failed with abcdef"),
                                        secrets=secrets)

    assert returned == {"note": "a [REDACTED] b [REDACTED] c [REDACTED] d"}
    assert launch_error["message"] == "failed with [REDACTED]"
    assert launch_error["traceback"].splitlines()[-1] == "RuntimeError: failed with [REDACTED]"
    assert _primary_cause(error, secrets=secrets) == "RuntimeError: failed with [REDACTED]"


@pytest.mark.anyio
async def test_the_mcp_transcript_holds_no_token_and_the_caller_still_gets_the_original(
    tmp_path, monkeypatch,
):
    """A task id that carries the token is rejected; the error echoes it back."""
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes/trace_testbed/task"),
        "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": SHAPED_BEARER,
    }.items():
        monkeypatch.setenv(name, value)
    transcript = tmp_path / "transcript.jsonl"
    stream = recorded_stdio(PROJECT, transcript, tmp_path / "server.stderr.log", trial="redaction")

    async with Client(stream, cache=None) as client:
        answer = await client.call_tool("launch_task", {
            "task_id": "unknown-" + SHAPED_BEARER, "model": "bedrock/converse/anthropic.claude-sonnet-4-6"})

    assert answer.is_error
    assert f"Unknown task 'unknown-{SHAPED_BEARER}'" in " ".join(
        block.text for block in answer.content if hasattr(block, "text"))
    records = [json.loads(line) for line in transcript.read_text().splitlines()]
    assert SHAPED_BEARER not in transcript.read_text()
    assert {record["direction"] for record in records
            if "[REDACTED]" in json.dumps(record["message"])} >= {
        "client_to_server", "client_to_server_sent", "server_to_client"}
    assert not (tmp_path / "runs").exists() or list((tmp_path / "runs").iterdir()) == []


def test_nested_escaped_secret_is_withheld(tmp_path):
    path = tmp_path / "result.json"
    text = json.dumps({"message": r'{"token":"bedrock\/secret"}'})
    path.write_text(text)

    _scrub_job_files(tmp_path, ["bedrock/secret"])

    assert json.loads(path.read_text()) == withheld(text, "nested escaped secret")


def test_verification_error_does_not_leave_later_files_unscrubbed(tmp_path):
    (tmp_path / "a.log").write_text(r"warning: bedrock\/secret")
    later = tmp_path / "z.json"
    later.write_text('{"token":"bedrock/secret"}')

    with pytest.raises(ValueError, match="a.log"):
        _scrub_job_files(tmp_path, ["bedrock/secret"])

    assert json.loads(later.read_text()) == {"token": "[REDACTED]"}


def test_console_warning_preserves_surrounding_events(tmp_path):
    console = tmp_path / "claude-code.txt"
    warning = "[WARN] bedrock/secret"
    console.write_text(f'{{"type":"system"}}\n{warning}\n{{"result":"bedrock/secret"}}\n')

    _scrub_job_files(tmp_path, ["bedrock/secret"])

    assert [json.loads(line) for line in console.read_text().splitlines()] == [
        {"type": "system"},
        withheld(warning, "console event cannot be decoded or redacted"),
        {"result": "[REDACTED]"},
    ]
