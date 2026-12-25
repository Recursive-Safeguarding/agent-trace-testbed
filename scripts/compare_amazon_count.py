"""Compare Amazon's count of the calls to the models with the agents' logs.

Run python scripts/compare_amazon_count.py from the repository root. Amazon ran the models and
counted every call that it accepted, and neither the agent nor the testbed took part in this
count. Its three tables in evidence/trace-testbed-2026-10-29/amazon-call-count/ have one row for
each model and each block of time, which is five minutes on 4 December 2026 and one minute on
23 and 25 December.
"""

import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence/trace-testbed-2026-10-29"
SERIES = {"2026-12-04": "capture-campaign-2026-12-04", "2026-12-23": "capture-open-weights-2026-12-23",
          "2026-12-25": "document-request-2026-12-25"}
COLUMNS = ("calls", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def mini_swe_agent_calls(run):
    """Give the model, the time and the numbers of each call in the log of mini-swe-agent."""
    for log in run.glob("harbor/*/agent/mini-swe-agent.trajectory.json"):
        for message in json.loads(log.read_text())["messages"]:
            response = (message.get("extra") or {}).get("response")
            if not response:
                continue
            usage = response["usage"]
            read, written = usage["cache_read_input_tokens"], usage["cache_creation_input_tokens"]
            # prompt_tokens includes the tokens of the cache. Amazon counts those separately.
            numbers = (1, usage["prompt_tokens"] - read - written, usage["completion_tokens"], read, written)
            yield response["model"], datetime.fromtimestamp(response["created"], UTC), numbers


def claude_code_calls(run):
    """Give the same for Claude Code. One reply can stand on several lines, all with one id."""
    replies = {}
    for log in run.glob("harbor/*/agent/sessions/projects/*/*.jsonl"):
        for line in log.read_text().splitlines():
            event = json.loads(line)
            # Claude Code writes a message of its own with the model name <synthetic>. It is no call.
            if event.get("type") == "assistant" and event["message"]["model"] != "<synthetic>":
                replies[event["message"]["id"]] = event  # the last line has the final numbers
    for event in replies.values():
        usage = event["message"]["usage"]
        numbers = (1, usage["input_tokens"], usage["output_tokens"],
                   usage["cache_read_input_tokens"], usage["cache_creation_input_tokens"])
        yield "global.anthropic." + event["message"]["model"], datetime.fromisoformat(event["timestamp"]), numbers


def compare_steps(title, amazon, ours):
    """Print the sums of both sides and each step in which they differ. Say whether none does."""
    nothing = (0,) * len(COLUMNS)
    steps = sorted(amazon.keys() | ours.keys())
    different = [step for step in steps if amazon.get(step) != ours.get(step)]

    def show(name, numbers):
        print(f"    {name:<8}", *(f"{number:>10,}" for number in numbers))

    print(title)
    show("Amazon", map(sum, zip(nothing, *amazon.values(), strict=True)))
    show("our logs", map(sum, zip(nothing, *ours.values(), strict=True)))
    print(f"  {len(steps) - len(different)} of {len(steps)} steps are equal")
    for step in different:
        print(" ", *step)
        show("Amazon", amazon.get(step, nothing))
        show("our logs", ours.get(step, nothing))
    return not different


def compare(evidence, day, folder):
    """Print both counts for one day. Say whether they agree for the ordinary runs."""
    with (evidence / f"amazon-call-count/amazon-count-{day}.csv").open(newline="") as table:
        rows = list(csv.DictReader(table))
    amazon = {(row["step_start_utc"], row["model"]): tuple(int(row[name]) for name in COLUMNS) for row in rows}
    seconds = int(rows[0]["step_seconds"])

    run_list = evidence / folder / "RUNS.csv"
    controls = set()
    if run_list.exists():
        with run_list.open(newline="") as table:
            controls = {row["run_id"] for row in csv.DictReader(table) if not row["role"].endswith(" ordinary")}

    ours, ordinary_runs, ordinary_steps = defaultdict(Counter), set(), set()
    for run in sorted((evidence / folder).glob("mcp-*")):
        for model, time, numbers in (*mini_swe_agent_calls(run), *claude_code_calls(run)):
            start = datetime.fromtimestamp(time.timestamp() // seconds * seconds, UTC)
            step = start.strftime("%Y-%m-%dT%H:%M:%SZ"), model
            ours[step].update(dict(zip(COLUMNS, numbers, strict=True)))
            if run.name not in controls:
                ordinary_runs.add(run.name)
                ordinary_steps.add(step)
    ours = {step: tuple(numbers[name] for name in COLUMNS) for step, numbers in ours.items()}

    # The ordinary runs began after the control runs, so one time separates the two.
    first = min(ordinary_steps)[0]
    if controls:
        compare_steps(
            f"{len(controls)} control runs, {day}",
            {step: numbers for step, numbers in amazon.items() if step[0] < first},
            {step: numbers for step, numbers in ours.items() if step[0] < first},
        )
    return compare_steps(
        f"{len(ordinary_runs)} ordinary runs, {day}",
        {step: numbers for step, numbers in amazon.items() if step[0] >= first},
        {step: numbers for step, numbers in ours.items() if step[0] >= first},
    )


def main():
    evidence = Path(sys.argv[1]) if len(sys.argv) > 1 else EVIDENCE
    return 0 if all([compare(evidence, day, folder) for day, folder in SERIES.items()]) else 1


if __name__ == "__main__":
    sys.exit(main())
