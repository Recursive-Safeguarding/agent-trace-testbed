#!/usr/bin/env python3
"""Compare the trace of a run with the copy that Amazon Bedrock keeps of each call to the model.

    python3 scripts/compare_with_amazon_copy.py --records FOLDER [--keep FOLDER] RUN_FOLDER... > comparison.csv

The agent's log is written in the sandbox in which the agent works, and the trace is made from that log. With model
invocation logging switched on, Bedrock stores the request and the answer of each call in a bucket that the agent cannot
reach. A request repeats the whole conversation so far, the results of the tools included. FOLDER is a download of that
bucket, or a folder of records that --keep wrote.
https://docs.aws.amazon.com/bedrock/latest/userguide/model-invocation-logging.html describes the records, and
runtimes/trace_testbed/README.md says how to switch the logging on and off.

For each run the program goes through the calls in their order and asks of the trace, and then of the agent's log:

    Is there one record for each call, and one call for each record?
    Does each request hold what the trace says had happened by then: the task, the texts, the tool calls with their
    names and arguments, and the results, character for character?
    Does each answer hold the text and the tool calls of the trace?

It writes one line for each run and ends with 1 if any run differs. Under agree stands

    yes                             everything that is compared agrees with the copy
    yes, all but the last result    the same, except that the copy does not hold the result of the last tool call,
                                    because no later request repeats it; most runs end like this
    no                              the first difference stands beside it, or that the run broke off and has no trace

For each agent step, texts_agree counts an exact match with the answer at that position, even for an empty text.
texts_differ_at lists the step numbers without a match. nonblank_texts and words count the steps with more than
blanks and the words separated by whitespace in the trace. An answer sent back takes its place among the calls
but has no agent step.

The program compares the task, the texts, the tool calls and the results. It does not compare the other fields, such as
the times, the token counts, the cost and the model name in the trace, or the description of the tools in a request. A
run is not covered if its log and its trace hold no answer of the model: it gets yes with 0 calls, even if the copy
holds calls of this run. A text after the last model call is not compared, because no later request repeats it. The
program does not check that the name and the times of a run fit its records.

Three things the copy cannot show, or shows only in part:

    results_not_in_copy  the results at the end of a run, which no later request repeats
    results_cut          results of which the model was told only the first and the last 5,000 characters, because the
                         scaffold cuts outputs of 10,000 characters and more; the copy holds that shortened text
    answers_sent_back    answers that the scaffold did not accept, for example because they called no tool. The trace
                         holds the scaffold's reply to them, and only the log holds the answers themselves

Whether a tool's result is what really happened in the sandbox is beyond both records.

Calls that were made while one of the runs was going on, but belong to none of them, are counted on standard error, and
so are failed calls, which Bedrock records without their request.

--keep writes the records of each run to FOLDER/RUN_ID.jsonl, without account number and identity. A request there holds
only the messages that are new; messagesRepeatedFromRecordBefore says how many of the record before it come first.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
import gzip
import json
from pathlib import Path
import sys


COLUMNS = ("run_id", "model", "calls_in_log", "calls_in_copy", "tool_calls", "results_compared", "results_not_in_copy",
           "results_cut", "answers_sent_back", "agent_steps", "nonblank_texts", "words", "texts_agree",
           "texts_differ_at", "agree", "difference")
AGENT = "mini-swe-agent"


# Amazon's records

def read_body(record: dict, side: str, file: Path) -> dict:
    """The request or the answer of a record; Bedrock puts one above 100 KB into an object of its own."""
    part = record.get(side) or {}
    if f"{side}BodyS3Path" not in part:
        return part.get(f"{side}BodyJson") or {}
    place = part[f"{side}BodyS3Path"]
    root = next((folder for folder in file.parents if (folder / "AWSLogs").is_dir()), file.parent)
    body = root / place[place.index("AWSLogs/"):]
    if not body.is_file():
        raise ValueError(f"{body.name}, which holds a request or an answer, is not in the folder of records; "
                         "download the bucket again")
    return json.loads(gzip.decompress(body.read_bytes()))


def read_records(folder: Path) -> list[dict]:
    """Every record in the folder, with its request and its answer in full."""
    records = []
    for file in sorted(folder.rglob("*.json.gz")):
        if file.parent.name == "data":
            continue
        for line in gzip.decompress(file.read_bytes()).decode().splitlines():
            record = json.loads(line)
            records.append(record | {"request": read_body(record, "input", file),
                                     "answer": read_body(record, "output", file)})
    for file in sorted(folder.rglob("*.jsonl")):
        messages = []
        for line in file.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            request = read_body(record, "input", file)
            messages = messages[:record["messagesRepeatedFromRecordBefore"]] + request["messages"]
            records.append(record | {"request": request | {"messages": messages},
                                     "answer": read_body(record, "output", file)})
    return records


def answer_content(record: dict) -> list[dict]:
    return ((record["answer"].get("output") or {}).get("message") or {}).get("content") or []


def content_of(messages: object) -> list[dict]:
    return [block for message in messages if isinstance(message.get("content"), list) for block in message["content"]]


def tool_use_ids(content: list[dict]) -> set[str]:
    return {block[kind]["toolUseId"] for block in content for kind in ("toolUse", "toolResult") if kind in block}


def was_during(record: dict, time: tuple[datetime, datetime]) -> bool:
    """Whether a call was made between two moments; Bedrock gives its time in whole seconds."""
    return time[0].replace(microsecond=0) <= datetime.fromisoformat(record["timestamp"]) <= time[1]


def records_of_run(records: list[dict], ids: set[str], time: tuple) -> tuple[list[dict], list[dict]]:
    """The records of one run in the order of its calls, and first calls of its task that no run goes on from.

    Bedrock gives each tool call an ID of its own, and a request repeats the IDs of all calls before it. So a record is
    the run's if it holds one of the run's IDs, or an ID that another record of the run holds. This finds a call even if
    the trace lacks it. Only a first request holds no ID: it is the same in every run of a task, and its answer has to
    tell. If no other request repeats that answer, and it was given while the run was going on, it may be the run's.
    """
    held = [(record, tool_use_ids(content_of(record["request"].get("messages") or [])),
             tool_use_ids(answer_content(record))) for record in records if record.get("operation") == "Converse"]
    ids, chosen, found = set(ids), [], True
    while found:
        found = [entry for entry in held if (entry[1] | entry[2]) & ids and entry not in chosen]
        chosen += found
        ids.update(*(asked | answered for _, asked, answered in found))
    mine = sorted((record for record, _, _ in chosen),
                  key=lambda record: (len(content_of(record["request"]["messages"])), record["timestamp"]))
    if not mine:
        return [], []
    repeated = set().union(*(asked for _, asked, _ in held))
    loose = [record for record, asked, answered in held
             if not asked and not answered & repeated and record not in mine
             and record["request"].get("messages") == mine[0]["request"]["messages"] and was_during(record, time)]
    return mine, loose


def keep(records: list[dict], file: Path) -> None:
    lines, before = [], []
    for record in records:
        messages, same = record["request"]["messages"], 0
        while same < min(len(messages), len(before)) and messages[same] == before[same]:
            same += 1
        lines.append({name: record[name] for name in ("timestamp", "region", "requestId", "operation", "modelId")} | {
            "messagesRepeatedFromRecordBefore": same,
            "input": {"inputBodyJson": record["request"] | {"messages": messages[same:]},
                      "inputTokenCount": record["input"]["inputTokenCount"]},
            "output": {"outputBodyJson": record["answer"], "outputTokenCount": record["output"]["outputTokenCount"]}})
        before = messages
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")


# One form for the trace, the log and the copy: a conversation is a list of entries such as ("text", "user", "Hello").

def call_entry(call_id: str, name: str, arguments: object) -> tuple:
    return "tool call", call_id, name, json.dumps(arguments, sort_keys=True, ensure_ascii=False)


def entries_of_message(role: str, content: list[dict]) -> list[tuple]:
    entries = []
    for block in content:
        match block:
            case {"text": str(text), **rest} if not rest:
                entries.append(("text", role, text))
            case {"toolUse": {"toolUseId": call_id, "name": name, "input": arguments, **more}, **rest} if not more | rest:
                entries.append(call_entry(call_id, name, arguments))
            case {"toolResult": {"toolUseId": call_id, "content": [{"text": str(text), **other}], **more}, **rest} \
                    if not other | more | rest:
                entries.append(("result", call_id, text))
            case _:
                raise ValueError(f"the copy holds content that this program does not know: {json.dumps(block)[:200]}")
    return entries


def request_entries(request: dict) -> list[tuple]:
    entries = entries_of_message("system", request.get("system") or [])
    for message in request["messages"]:
        entries += entries_of_message(message["role"], message["content"])
    return entries


def answer_entries(text: str | None, calls: list[tuple]) -> list[tuple]:
    return [("text", "assistant", text or ""), *calls]


def copied_answer(record: dict) -> list[tuple]:
    entries = entries_of_message("assistant", answer_content(record))
    return answer_entries("".join(entry[2] for entry in entries if entry[0] == "text"),
                          [entry for entry in entries if entry[0] != "text"])


# What the trace and the log say: ("told", place, entries) and ("answered", place, entries, sent back). The trace does not
# hold an answer that was sent back, so its entries are None there.

def trace_events(trace: dict) -> list[tuple]:
    events = []
    for step in trace["steps"]:
        place = f"step {step['step_id']}"
        if step["source"] != "agent":
            events.append(("told", place, [("text", step["source"], step["message"])]))
            continue
        calls = [call_entry(call["tool_call_id"], call["function_name"], call["arguments"])
                 for call in step.get("tool_calls") or []]
        events.append(("answered", place, answer_entries(step["message"], calls), False))
        for result in (step.get("observation") or {}).get("results", []):
            if result.get("source_call_id") is None:
                events.append(("answered", f"{place}, an answer that was sent back", None, True))
                events.append(("told", place, [("text", "user", result["content"])]))
            else:
                events.append(("told", place, [("result", result["source_call_id"], result["content"])]))
    return events


def log_events(log: dict) -> list[tuple]:
    def answer(message: dict) -> list[tuple]:
        return answer_entries(message.get("content"), [
            call_entry(call["id"], call["function"]["name"], json.loads(call["function"]["arguments"] or "{}"))
            for call in message.get("tool_calls") or []])

    events, number = [], 0
    for message in log["messages"]:
        role, response = message["role"], (message.get("extra") or {}).get("response")
        if role == "assistant" or (role == "user" and response):
            number += 1
            given = message if role == "assistant" else response["choices"][0]["message"]
            events.append(("answered", f"call {number}", answer(given), role == "user"))
        if role == "tool":
            events.append(("told", f"call {number}", [("result", message["tool_call_id"], message["content"])]))
        elif role in ("system", "user"):
            events.append(("told", f"call {number}", [("text", role, message["content"])]))
    return events


# The comparison

class Difference(Exception):
    """The first place where the copy and the trace, or the copy and the log, say different things."""


def show(entry: tuple | None, other: tuple | None) -> str:
    """An entry in a few words, from shortly before the first character in which it differs from the other one."""
    if entry is None:
        return "nothing"
    *names, text = entry
    start = 0
    if other is not None and other[:-1] == entry[:-1]:
        start = next((place for place, (left, right) in enumerate(zip(text, other[-1])) if left != right),
                     min(len(text), len(other[-1])))
        start = max(0, start - 20)
    return f"{' '.join(names)} {'...' if start else ''}{text[start:start + 80]!r}"


def require_same(told: list[tuple], copied: list[tuple], source: str, place: str, part: str) -> None:
    if told == copied:
        return
    at = next((place for place, (left, right) in enumerate(zip(told, copied)) if left != right), min(len(told), len(copied)))
    left, right = (entries[at] if at < len(entries) else None for entries in (told, copied))
    raise Difference(f"{source}, {place}: in the {part}, the {source} has {show(left, right)}, "
                     f"the copy has {show(right, left)}")


def text_counts(events: list[tuple], records: list[dict]) -> dict:
    """Keep counting past the first difference, without skipping ahead to find a matching text."""
    calls = (event for event in events if event[0] == "answered")
    steps = nonblank = words = 0
    different = []
    for index, (_, place, entries, sent_back) in enumerate(calls):
        if sent_back:
            continue
        text = entries[0][2]
        steps += 1
        nonblank += bool(text.strip())
        words += len(text.split())
        if index >= len(records) or text != records[index]["entries"][0][2]:
            different.append(place.removeprefix("step "))
    return {"agent_steps": steps, "nonblank_texts": nonblank, "words": words,
            "texts_agree": steps - len(different), "texts_differ_at": " ".join(different)}


def compare(events: list[tuple], records: list[dict], source: str) -> list[tuple]:
    """Go through the calls in their order. Return the results that no request of the copy repeats."""
    conversation, waiting, left = [], [], list(records)
    for kind, place, entries, *sent_back in events:
        if kind == "told":
            waiting += entries
            continue
        if not left:
            raise Difference(f"{source}, {place}: the copy holds no call for it")
        record = left.pop(0)
        conversation += waiting
        waiting = []
        require_same(conversation, request_entries(record["request"]), source, place, "request")
        if entries is None:
            continue
        require_same(entries, record["entries"], source, place, "answer")
        if not sent_back[0]:
            # A text of blanks alone is not repeated in the requests that follow: Bedrock would refuse it.
            conversation += [entry for entry in entries if entry[0] != "text" or entry[2].strip()]
    if left:
        raise Difference(f"{source}: the copy holds {len(left)} more calls, the first at {left[0]['timestamp']}")
    return [entry for entry in waiting if entry[0] == "result"]


def is_cut(text: str) -> bool:
    try:
        return "elided_chars" in json.loads(text)
    except (TypeError, ValueError):
        return False


def one(run: Path, pattern: str) -> Path:
    found = list(run.glob(pattern))
    if len(found) != 1:
        raise ValueError(f"{run}: {len(found)} files {pattern} instead of one")
    return found[0]


def compare_run(run: Path, records: list[dict], keep_in: Path | None) -> tuple[dict, list[dict], tuple | None]:
    """The run's line of the table, its records, and when its agent began and ended."""
    for name in ("launch.json", "trajectory.json"):
        if not (run / name).is_file():
            return {"run_id": run.name, "agree": "no", "difference": f"the run has no {name}"}, [], None
    launch = json.loads((run / "launch.json").read_text())
    if launch["agent"] != AGENT:
        raise ValueError(f"{launch['run_id']}: this program reads the log of {AGENT}, not of {launch['agent']}")
    log_file = one(run, f"harbor/*/agent/{AGENT}.trajectory.json")
    log = log_events(json.loads(log_file.read_text()))
    trace = json.loads((run / "trajectory.json").read_text())
    execution = json.loads((log_file.parents[1] / "result.json").read_text())["agent_execution"]
    time = datetime.fromisoformat(execution["started_at"]), datetime.fromisoformat(execution["finished_at"])
    model = launch["model"].rsplit("/", 1)[-1]

    answered = [event for event in log if event[0] == "answered"]
    ids = {entry[1] for event in log for entry in event[2] if entry[0] != "text"}
    ids |= {call["tool_call_id"] for step in trace["steps"] for call in step.get("tool_calls") or []}
    mine, loose = records_of_run(records, ids, time)
    if keep_in and mine:
        keep(loose + mine, keep_in / f"{launch['run_id']}.jsonl")

    results = [entry for event in log if event[0] == "told" for entry in event[2] if entry[0] == "result"]
    row = {"run_id": launch["run_id"], "model": model, "calls_in_log": len(answered), "calls_in_copy": len(mine),
           "tool_calls": sum(entry[0] == "tool call" for event in answered if not event[3] for entry in event[2]),
           "results_cut": sum(is_cut(entry[2]) for entry in results),
           "answers_sent_back": sum(event[3] for event in answered)}
    try:
        events = trace_events(trace)
        calls = [record | {"entries": copied_answer(record)} for record in mine]
        row.update(text_counts(events, calls))
        for step in trace["steps"]:
            if step["source"] == "agent" and step.get("reasoning_content") not in (None, step["message"]):
                raise Difference(f"trace, step {step['step_id']}: reasoning_content is not the text of the answer")
        for record in mine:
            if record["modelId"].rsplit("/", 1)[-1] != model:
                raise Difference(f"the copy holds a call to {record['modelId']}")
        not_in_copy = compare(events, calls, "trace")
        if compare(log, calls, "log") != not_in_copy:
            raise Difference("trace and log: they differ in a result that the copy does not hold, that of the last tool call")
        if loose:
            raise Difference(f"the copy holds {len(loose)} first calls of this task that no run goes on from, "
                             f"the first at {loose[0]['timestamp']}")
    except Difference as difference:
        return row | {"agree": "no", "difference": str(difference)}, mine, time
    missing = len(not_in_copy)
    verdict = "yes" if not missing else f"yes, all but the last {'result' if missing == 1 else f'{missing} results'}"
    return row | {"results_compared": len(results) - missing, "results_not_in_copy": missing,
                  "agree": verdict, "difference": ""}, mine, time


def report_other_calls(records: list[dict], compared: list[tuple]) -> None:
    """Count the calls that were made during a run and belong to none; an agent may have called the model by itself."""
    known = {record["requestId"] for _, mine, _ in compared for record in mine}
    times = [time for _, _, time in compared if time]
    others = [record for record in records
              if record["requestId"] not in known and any(was_during(record, time) for time in times)]
    failed = sum("errorCode" in record for record in others)
    if len(others) > failed:
        print(f"{len(others) - failed} calls to a model while a run was going on belong to none of the runs", file=sys.stderr)
    if failed:
        print(f"{failed} failed call{'s' * (failed > 1)} while a run was going on", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--records", type=Path, required=True, metavar="FOLDER")
    parser.add_argument("--keep", type=Path, metavar="FOLDER")
    parser.add_argument("runs", type=Path, nargs="+", metavar="RUN_FOLDER")
    arguments = parser.parse_args()
    try:
        records = read_records(arguments.records)
        compared = [compare_run(run, records, arguments.keep) for run in arguments.runs]
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    table = csv.DictWriter(sys.stdout, COLUMNS, lineterminator="\n")
    table.writeheader()
    table.writerows(row for row, _, _ in compared)
    report_other_calls(records, compared)
    return 1 if any(row["agree"] == "no" for row, _, _ in compared) else 0


if __name__ == "__main__":
    raise SystemExit(main())
