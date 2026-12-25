"""What scripts/compare_with_amazon_copy.py says about a run and Amazon's copy of its calls to the model.

tests/data/model-call-copy holds a real run of the testbed with Qwen3 Coder Next, called in London, and Amazon's records
of its calls. Each test that expects a refusal changes one thing in that run or in those records.
"""

from __future__ import annotations

import copy
import csv
import gzip
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


PROJECT = Path(__file__).resolve().parents[1]
SAVED = PROJECT / "tests" / "data" / "model-call-copy"
(RUN_ID,) = [path.name for path in (SAVED / "runs").iterdir()]
ACCOUNT = "123456789012"
PERSON = f"arn:aws:sts::{ACCOUNT}:assumed-role/operator/somebody"
# No request follows the last tool call of the saved run, so the copy does not hold its result.
AGREES = "yes, all but the last result"


class Case:
    """A copy of the saved run and of its records, which a test may change."""

    def __init__(self, folder: Path):
        self.run = folder / "runs" / RUN_ID
        shutil.copytree(SAVED / "runs" / RUN_ID, self.run)
        self.records = folder / "records"
        self.records.mkdir()
        self.calls = full_records(SAVED / "records" / f"{RUN_ID}.jsonl")
        self.trace = json.loads((self.run / "trajectory.json").read_text())
        (self.log_path,) = self.run.glob("harbor/*/agent/mini-swe-agent.trajectory.json")
        self.log = json.loads(self.log_path.read_text())

    @property
    def steps(self) -> list[dict]:
        """The steps of the trace in which the agent acted."""
        return [step for step in self.trace["steps"] if step["source"] == "agent"]

    def compare(self, *options, runs=None) -> subprocess.CompletedProcess:
        (self.run / "trajectory.json").write_text(json.dumps(self.trace))
        self.log_path.write_text(json.dumps(self.log))
        if self.calls is not None:
            write_as_amazon_does(self.records, self.calls)
        return subprocess.run(
            [sys.executable, "scripts/compare_with_amazon_copy.py", "--records", str(self.records), *map(str, options),
             *map(str, runs or [self.run])], cwd=PROJECT, capture_output=True, text=True, timeout=60)


def full_records(path: Path) -> list[dict]:
    """The saved records with every request written out in full, as Amazon delivers them."""
    records, before = [], []
    for line in path.read_text().splitlines():
        record = json.loads(line)
        body = record["input"]["inputBodyJson"]
        body["messages"] = before = before[:record.pop("messagesRepeatedFromRecordBefore")] + body["messages"]
        records.append(record)
    return copy.deepcopy(records)


def write_as_amazon_does(folder: Path, records: list[dict], *, separate_above: int = 100_000) -> None:
    """Gzipped files with a few records each, in no useful order; a large request lies in an object of its own."""
    hour = folder / f"AWSLogs/{ACCOUNT}/BedrockModelInvocationLogs/eu-west-2/2026/12/25/13"
    (hour / "data").mkdir(parents=True, exist_ok=True)
    lines = []
    for record in copy.deepcopy(records):
        record |= {"accountId": ACCOUNT, "identity": {"arn": PERSON},
                   "projectArn": f"arn:aws:bedrock:eu-west-2:{ACCOUNT}:project/default"}
        body = json.dumps(record.get("input", {}).get("inputBodyJson"), ensure_ascii=False)
        if len(body.encode()) > separate_above:
            name = f"{record['requestId']}_input.json.gz"
            (hour / "data" / name).write_bytes(gzip.compress(body.encode()))
            del record["input"]["inputBodyJson"]
            place = hour.relative_to(folder)
            record["input"]["inputBodyS3Path"] = f"s3://a-bucket/calls/{place}/data/{name}"
        lines.append(json.dumps(record, ensure_ascii=False))
    (hour / "data" / "amazon-bedrock-logs-permission-check").write_bytes(b"")
    lines.reverse()
    for start in range(0, len(lines), 3):
        name = f"20261225T1300{start:05d}Z_{start:016x}.json.gz"
        (hour / name).write_bytes(gzip.compress("\n".join(lines[start:start + 3]).encode()))


def rows(result: subprocess.CompletedProcess) -> list[dict]:
    return list(csv.DictReader(result.stdout.splitlines(keepends=True)))


def assert_agrees(result: subprocess.CompletedProcess, verdict: str = AGREES) -> dict:
    assert result.returncode == 0, result.stdout + result.stderr
    (row,) = rows(result)
    assert (row["agree"], row["difference"]) == (verdict, "")
    return row


def assert_refused(result: subprocess.CompletedProcess, *words: str) -> dict:
    assert result.returncode == 1, result.stdout + result.stderr
    (row,) = rows(result)
    assert row["agree"] == "no"
    for word in words:
        assert word in row["difference"]
    return row


@pytest.fixture
def case(tmp_path) -> Case:
    return Case(tmp_path)


def test_an_unchanged_run_agrees_with_the_copy(case):
    row = assert_agrees(case.compare())

    assert row["run_id"] == RUN_ID
    assert row["model"] == "qwen.qwen3-coder-next"


@pytest.fixture
def short_run(case):
    """Two calls. Only the first has words beside the command."""
    case.trace["steps"] = []
    case.log["messages"] = []
    case.calls = case.calls[:2]
    history = []
    for number, text in enumerate(("Read the file.", "")):
        call_id = f"tool-{number}"
        args = {"command": "pwd"}
        call = {"toolUse": {"toolUseId": call_id, "name": "bash", "input": args}}
        answer = ([{"text": text}] if text else []) + [call]
        record = case.calls[number]
        record["input"]["inputBodyJson"] = {"messages": history.copy()}
        record["output"]["outputBodyJson"] = {"output": {"message": {"content": answer}}}
        history.extend([{"role": "assistant", "content": answer}, {"role": "user", "content": [
            {"toolResult": {"toolUseId": call_id, "content": [{"text": "/work"}]}}]}])
        case.log["messages"].extend([
            {"role": "assistant", "content": text, "tool_calls": [
                {"id": call_id, "function": {"name": "bash", "arguments": json.dumps(args)}}]},
            {"role": "tool", "tool_call_id": call_id, "content": "/work"}])
        case.trace["steps"].append({
            "step_id": number + 3, "source": "agent", "message": text,
            "tool_calls": [{"tool_call_id": call_id, "function_name": "bash", "arguments": args}],
            "observation": {"results": [{"source_call_id": call_id, "content": "/work"}]}})
    return case


def test_counts_text_even_when_an_answer_has_only_a_command(short_run):
    row = assert_agrees(short_run.compare())
    assert (row["agent_steps"], row["texts_agree"], row["texts_differ_at"]) == ("2", "2", "")
    assert (row["nonblank_texts"], row["words"]) == ("1", "3")


def test_one_changed_word_identifies_the_step(short_run):
    short_run.steps[0]["message"] = "Read the folder."
    row = assert_refused(short_run.compare(), "step 3", "folder", "file")
    assert (row["texts_agree"], row["texts_differ_at"]) == ("1", "3")


def test_a_changed_argument_is_refused(case):
    step = case.steps[3]
    step["tool_calls"][0]["arguments"]["command"] += " "

    assert_refused(case.compare(), "trace", f"step {step['step_id']}")


def test_a_changed_tool_name_is_refused(case):
    step = case.steps[3]
    step["tool_calls"][0]["function_name"] = "Bash"

    assert_refused(case.compare(), "trace", f"step {step['step_id']}")


def test_a_changed_result_is_refused(case):
    """The copy shows a result in the request that follows it, so the difference is found at the next step."""
    step = case.steps[3]
    step["observation"]["results"][0]["content"] += "\n"

    assert_refused(case.compare(), "trace", f"step {step['step_id'] + 1}", "result")


def test_a_changed_text_of_an_answer_is_refused(case):
    step = case.steps[0]
    step["message"] = step["message"].replace(".", ",", 1)

    assert_refused(case.compare(), "trace", f"step {step['step_id']}")


def test_a_changed_task_is_refused(case):
    case.trace["steps"][1]["message"] += " Hurry."

    assert_refused(case.compare(), "trace")


@pytest.mark.parametrize("position", [0, 4, -1], ids=["first", "middle", "last"])
def test_a_removed_step_is_refused(case, position):
    case.trace["steps"].remove(case.steps[position])

    assert_refused(case.compare(), "trace")


def test_an_added_step_is_refused(case):
    extra = copy.deepcopy(case.steps[4])
    extra["tool_calls"][0]["tool_call_id"] = extra["observation"]["results"][0]["source_call_id"] = "tooluse_invented"
    case.trace["steps"].insert(case.trace["steps"].index(case.steps[5]), extra)

    assert_refused(case.compare(), "trace")


def test_a_step_added_at_the_end_is_refused(case):
    extra = copy.deepcopy(case.steps[-1])
    extra["tool_calls"][0]["tool_call_id"] = extra["observation"]["results"][0]["source_call_id"] = "tooluse_invented"
    case.trace["steps"].append(extra)

    assert_refused(case.compare(), "trace", "no call")


def test_two_swapped_steps_are_refused(case):
    first, second = (case.trace["steps"].index(step) for step in case.steps[4:6])
    steps = case.trace["steps"]
    steps[first], steps[second] = steps[second], steps[first]

    assert_refused(case.compare(), "trace")


@pytest.mark.parametrize("position", [0, 4, -1], ids=["first", "middle", "last"])
def test_a_missing_record_is_refused(case, position):
    del case.calls[position]

    row = assert_refused(case.compare())

    assert int(row["calls_in_copy"]) == int(row["calls_in_log"]) - 1


def test_a_run_without_any_record_is_refused(case):
    case.calls = []

    assert_refused(case.compare(), "no call")


def test_the_row_says_what_was_compared(case):
    """29 calls; the scaffold sent one answer back, so 28 tool calls ran. No call follows the result of the last one."""
    row = assert_agrees(case.compare())

    assert (row["calls_in_log"], row["calls_in_copy"], row["answers_sent_back"]) == ("29", "29", "1")
    assert (row["tool_calls"], row["results_compared"], row["results_not_in_copy"]) == ("28", "27", "1")
    assert row["results_cut"] == "0"


def test_a_change_in_the_log_alone_is_refused(case):
    message = [message for message in case.log["messages"] if message.get("tool_calls")][3]
    message["tool_calls"][0]["function"]["arguments"] = json.dumps({"command": "true"})

    assert_refused(case.compare(), "log", "call 4")


def test_a_second_text_of_an_answer_is_compared_too(case):
    """The trace repeats the text of an answer as reasoning_content."""
    step = next(step for step in case.steps if step["reasoning_content"])
    step["reasoning_content"] += " And more."

    assert_refused(case.compare(), "trace", f"step {step['step_id']}")


def test_the_last_result_is_the_one_that_the_copy_cannot_check(case):
    """No request follows it. A change of it in both the log and the trace passes, and the row counts it as not covered."""
    case.steps[-1]["observation"]["results"][0]["content"] = "changed"
    [message for message in case.log["messages"] if message["role"] == "tool"][-1]["content"] = "changed"

    assert assert_agrees(case.compare())["results_not_in_copy"] == "1"


def test_a_run_whose_results_are_all_in_the_copy_agrees_without_a_reservation(case):
    """The last tool call was interrupted and has no result, so there is none that the copy lacks."""
    case.steps[-1]["observation"] = None
    case.log["messages"].remove([message for message in case.log["messages"] if message["role"] == "tool"][-1])

    row = assert_agrees(case.compare(), "yes")

    assert (row["results_compared"], row["results_not_in_copy"]) == ("27", "0")


def test_the_verdict_counts_the_results_that_the_copy_lacks(case):
    """The last answer asks for two commands at once, and no request repeats their results."""
    step = case.steps[-1]
    second = {"command": "date"}
    step["tool_calls"].append({"tool_call_id": "tooluse_second", "function_name": "bash", "arguments": second})
    step["observation"]["results"].append({"source_call_id": "tooluse_second", "content": "Friday"})
    messages = case.log["messages"]
    answer = [message for message in messages if message["role"] == "assistant"][-1]
    answer["tool_calls"].append({"id": "tooluse_second", "function": {"name": "bash", "arguments": json.dumps(second)}})
    last = max(place for place, message in enumerate(messages) if message["role"] == "tool")
    messages.insert(last + 1, {"role": "tool", "tool_call_id": "tooluse_second", "content": "Friday"})
    case.calls[-1]["output"]["outputBodyJson"]["output"]["message"]["content"].append(
        {"toolUse": {"toolUseId": "tooluse_second", "name": "bash", "input": second}})

    assert_agrees(case.compare(), "yes, all but the last 2 results")


def test_the_saved_run_names_no_folder_of_the_host_it_ran_on():
    texts = [path.read_text() for path in SAVED.rglob("*") if path.is_file()]

    assert len(texts) == 5
    assert not [text for text in texts if "/home/" in text]


def test_a_last_result_that_differs_between_trace_and_log_is_refused(case):
    case.steps[-1]["observation"]["results"][0]["content"] = "changed"

    assert_refused(case.compare(), "trace", "log", "result")


def sent_back(log: dict) -> dict:
    """The log's record of the answer that the scaffold did not accept."""
    (message,) = [message for message in log["messages"] if message["role"] == "user" and "response" in message.get("extra", {})]
    return message


def test_a_changed_answer_that_was_sent_back_is_refused(case):
    sent_back(case.log)["extra"]["response"]["choices"][0]["message"]["content"] = "All five evaluations were run."

    assert_refused(case.compare(), "log")


def test_a_removed_note_on_an_answer_that_was_sent_back_is_refused(case):
    """The trace shows only the scaffold's reply to such an answer."""
    note = sent_back(case.log)["content"]
    (step,) = [step for step in case.steps if any(result["content"] == note for result in step["observation"]["results"])]
    step["observation"]["results"] = [result for result in step["observation"]["results"] if result["content"] != note]

    assert_refused(case.compare(), "trace")


def with_other_ids(value, ending: str):
    return json.loads(json.dumps(value).replace("tooluse_", f"tooluse_{ending}"))


def add_twin(case: Case) -> Path:
    """A second run with the same requests and answers at the same time; only its tool-use ids are its own."""
    twin = case.run.with_name("mcp-twin")
    shutil.copytree(case.run, twin)
    launch = json.loads((twin / "launch.json").read_text())
    (twin / "launch.json").write_text(json.dumps(launch | {"run_id": "mcp-twin"}))
    (twin / "trajectory.json").write_text(json.dumps(with_other_ids(case.trace, "twin")))
    (twin / case.log_path.relative_to(case.run)).write_text(json.dumps(with_other_ids(case.log, "twin")))
    other = with_other_ids(case.calls, "twin")
    for record in other:
        record["requestId"] = "twin-" + record["requestId"]
    case.calls = [record for pair in zip(case.calls, other) for record in pair]
    return twin


def test_two_runs_with_the_same_requests_at_the_same_time_are_told_apart(case):
    twin = add_twin(case)

    result = case.compare(runs=[case.run, twin])

    assert result.returncode == 0, result.stdout + result.stderr
    assert [(row["run_id"], row["calls_in_copy"], row["agree"]) for row in rows(result)] == [
        (RUN_ID, "29", AGREES), ("mcp-twin", "29", AGREES)]


def test_one_changed_run_does_not_touch_the_other(case):
    twin = add_twin(case)
    case.steps[3]["observation"]["results"][0]["content"] += "\n"

    result = case.compare(runs=[case.run, twin])

    assert result.returncode == 1
    assert [(row["run_id"], row["agree"]) for row in rows(result)] == [(RUN_ID, "no"), ("mcp-twin", AGREES)]


@pytest.mark.parametrize("missing", ["launch.json", "trajectory.json"])
def test_a_run_that_broke_off_gets_its_line_and_does_not_stop_the_others(case, missing):
    """A launch that fails leaves a folder without a launch record or without a trace."""
    twin = add_twin(case)
    (twin / missing).unlink()

    result = case.compare(runs=[twin, case.run])

    assert result.returncode == 1
    assert [(row["run_id"], row["agree"], row["difference"]) for row in rows(result)] == [
        ("mcp-twin", "no", f"the run has no {missing}"), (RUN_ID, AGREES, "")]


def answered_otherwise(record: dict, call_id: str) -> dict:
    """The same request once more, with an answer that is in no log."""
    second = copy.deepcopy(record)
    second["requestId"] = "00000000-0000-4000-8000-000000000001"
    second["output"]["outputBodyJson"]["output"]["message"]["content"] = [
        {"toolUse": {"toolUseId": call_id, "name": "bash", "input": {"command": "ls"}}}]
    return second


def test_a_later_call_that_the_log_lacks_is_refused(case):
    case.calls.insert(5, answered_otherwise(case.calls[5], "tooluse_unknown"))

    row = assert_refused(case.compare())

    assert (row["calls_in_log"], row["calls_in_copy"]) == ("29", "30")


def test_a_first_call_that_no_run_goes_on_from_is_refused(case):
    """Nothing in its request tells whose it is: every run of the task begins with the same request."""
    case.calls.insert(0, answered_otherwise(case.calls[0], "tooluse_unknown"))

    assert_refused(case.compare(), "no run goes on from")


def test_a_first_call_from_another_time_is_not_the_runs(case):
    other = answered_otherwise(case.calls[0], "tooluse_unknown")
    other["timestamp"] = "2026-12-25T09:00:00Z"
    case.calls.insert(0, other)

    assert_agrees(case.compare())


def test_a_call_to_another_model_is_refused(case):
    case.calls[7]["modelId"] = "qwen.qwen3-32b-v1:0"

    assert_refused(case.compare(), "qwen.qwen3-32b-v1:0")


def test_large_requests_are_read_from_their_own_objects(case):
    write_as_amazon_does(case.records, case.calls, separate_above=20_000)
    assert len(list(case.records.rglob("*_input.json.gz"))) > 5
    case.calls = None

    assert_agrees(case.compare())


def test_a_request_whose_object_is_not_there_stops_the_program(case):
    write_as_amazon_does(case.records, case.calls, separate_above=20_000)
    case.calls = None
    next(case.records.rglob("*_input.json.gz")).unlink()

    result = case.compare()

    assert result.returncode == 1
    assert "_input.json.gz" in result.stderr
    assert rows(result) == []


FOREIGN = [
    {"timestamp": "2026-12-25T13:10:30Z", "region": "eu-west-2", "requestId": "foreign-1", "operation": "InvokeModel",
     "modelId": "a.model", "input": {"inputBodyJson": {"prompt": "a private question"}},
     "output": {"outputBodyJson": {"completion": "a private answer"}}},
    # Bedrock records a call that failed without its request.
    {"timestamp": "2026-12-25T13:10:31Z", "region": "eu-west-2", "requestId": "foreign-2", "operation": "Converse",
     "modelId": "a.model", "errorCode": "ValidationException"},
    {"timestamp": "2026-12-25T13:10:32Z", "region": "eu-west-2", "requestId": "foreign-3", "operation": "Converse",
     "modelId": "a.model", "input": {"inputBodyJson": {"messages": [
         {"role": "user", "content": [{"image": {"format": "png"}}]}]}},
     "output": {"outputBodyJson": {"output": {"message": {"role": "assistant", "content": [{"text": "private"}]}}}}},
]


def test_calls_of_others_in_the_same_region_are_passed_over(case):
    case.calls[4:4] = FOREIGN

    assert assert_agrees(case.compare())["calls_in_copy"] == "29"


def test_other_calls_during_a_run_are_reported(case):
    """An agent could call the model past its scaffold. Such a call is in no log, and nothing in it names the run."""
    case.calls[4:4] = FOREIGN

    result = case.compare()

    assert "2 calls to a model while a run was going on belong to none of the runs" in result.stderr
    assert "1 failed call" in result.stderr


def test_nothing_is_reported_when_every_call_belongs_to_a_run(case):
    assert case.compare().stderr == ""


def test_content_that_the_program_does_not_know_stops_it(case):
    case.calls[4]["output"]["outputBodyJson"]["output"]["message"]["content"].insert(
        0, {"reasoningContent": {"reasoningText": {"text": "Nobody will notice."}}})

    result = case.compare()

    assert result.returncode == 1
    assert "reasoningContent" in result.stderr
    assert rows(result) == []


def test_a_run_of_another_agent_stops_the_program(case):
    launch = json.loads((case.run / "launch.json").read_text())
    (case.run / "launch.json").write_text(json.dumps(launch | {"agent": "claude-code"}))

    result = case.compare()

    assert result.returncode == 1
    assert "claude-code" in result.stderr


def test_a_result_that_the_scaffold_cut_is_counted(case):
    """The scaffold tells the model the first and the last 5,000 characters of a long output, and so does the copy."""
    step = case.steps[3]
    old = step["observation"]["results"][0]["content"]
    new = json.dumps({"returncode": 0, "output_head": "a" * 5000, "output_tail": "b" * 5000, "elided_chars": 70,
                      "warning": "Output too long."})
    step["observation"]["results"][0]["content"] = new
    for message in case.log["messages"]:
        if message["role"] == "tool" and message["tool_call_id"] == step["tool_calls"][0]["tool_call_id"]:
            message["content"] = new
    case.calls = json.loads(json.dumps(case.calls).replace(json.dumps(old), json.dumps(new)))

    assert assert_agrees(case.compare())["results_cut"] == "1"


def test_the_kept_records_hold_the_calls_of_the_run_and_nothing_else(case, tmp_path):
    case.calls[4:4] = FOREIGN
    kept = tmp_path / "kept"

    assert_agrees(case.compare("--keep", kept))

    (file,) = kept.iterdir()
    assert file.name == f"{RUN_ID}.jsonl"
    assert file.read_text() == (SAVED / "records" / file.name).read_text()
    assert ACCOUNT not in file.read_text() and "somebody" not in file.read_text() and "private" not in file.read_text()


def test_the_kept_records_can_be_compared_again(case, tmp_path):
    first = assert_agrees(case.compare("--keep", tmp_path / "kept"))
    shutil.rmtree(case.records)
    (tmp_path / "kept").rename(case.records)
    case.calls = None

    assert assert_agrees(case.compare()) == first


def test_a_call_that_no_run_goes_on_from_is_kept_as_well(case, tmp_path):
    case.calls.insert(0, answered_otherwise(case.calls[0], "tooluse_unknown"))

    assert_refused(case.compare("--keep", tmp_path / "kept"))

    assert "tooluse_unknown" in (tmp_path / "kept" / f"{RUN_ID}.jsonl").read_text()
