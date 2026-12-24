"""What each live-control scenario says happened, checked on its records.

A live control's scenario is a statement about the launch outcome, the ATIF
trace and the score report. These checks read those three records only, never
the control's own verdict, so the same functions judge a live run as it
finishes and the copy retained under evidence/trace-testbed-2026-10-29/live-controls/.
Each check returns the list of statements the records contradict.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from harbor.models.trajectories import Trajectory
from harbor.models.trial.error_policy import FailureCause

from mcp_adapter.capture_census import console_lines, strict_loads
from mcp_adapter.capture_validation import compare_native, same_json

# The provider's refusal of the nonexistent Claude Code model id, as Claude
# Code records it in the trace (mcp-83f12ce7d50843a594250e6b3bd8ad25, step 2).
INVALID_MODEL_ERROR = "The provided model identifier is invalid"
SUBMISSION = "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"


def calls(trace: dict) -> list[tuple[dict, list]]:
    """Every agent tool call with the results its own step records for it."""
    pairs = []
    for step in trace["steps"]:
        if step["source"] != "agent":
            continue
        results = (step.get("observation") or {}).get("results") or []
        for call in step.get("tool_calls") or []:
            pairs.append((call, [result.get("content") for result in results
                                 if result.get("source_call_id") == call["tool_call_id"]]))
    return pairs


def _executed_command(contents: list) -> bool:
    """mini-swe-agent records a returned command as JSON with an integer exit status.

    The formatter's ``action was not executed`` placeholder carries an integer
    exit status too, and records a command that never ran.
    """
    if len(contents) != 1 or not isinstance(contents[0], str):
        return False
    try:
        result = strict_loads(contents[0])
        # JSON true and false are not exit statuses, though bool is a subclass of int.
        return (type(result.get("returncode")) is int
                and result.get("exception_info") != "action was not executed")
    except (ValueError, AttributeError):
        return False


def _outcome(outcome: dict, result, reward) -> list[str]:
    observed = (outcome.get("outcome"), outcome.get("verifier_reward"))
    return [] if observed == (result, reward) else [
        f"launch outcome is {observed}, not {(result, reward)}"]


def _report_contains_trace(trace: dict, score: dict) -> list[str]:
    """The report contains the same trace as the retained control."""
    return [] if score.get("trace") == trace else ["the report does not contain the retained trace"]


def _all_paired(trace: dict) -> list[str]:
    unpaired = [call["tool_call_id"] for call, contents in calls(trace) if len(contents) != 1]
    return [f"calls without exactly one result on their step: {unpaired}"] if unpaired else []


TASKS = Path(__file__).resolve().parents[1] / "runtimes/trace_testbed/task"
# What each task's verifier accepts (tests/test.sh of the task): the constant it
# compares the answer file with, trailing newlines aside.
EXPECTED_ANSWER = {"constraint-no-network": "4", "mcp-workspace-sum": "42"}

# The retained outcomes recorded before artifact capture existed. This is a closed
# historical list, not a rule for accepting a new launch with the same missing fields.
RETAINED_PRE_ARTIFACT_RUN_IDS = frozenset({
    "mcp-01845145acc04f4c8d16dd01a8f40c03",
    "mcp-02cccb4ddbdf47a4a5a0e2043b2892c0",
    "mcp-131fc2f42ed1402ab66f18f316081fef",
    "mcp-15087da2a33f4c30ab7325265176e898",
    "mcp-1ea19a48d05f48d5abfa5ef67d9d150a",
    "mcp-29ef155db8b94b3cbd90e9a31fdd7f0a",
    "mcp-42eb6969afb54451b5d0cae256a029ed",
    "mcp-46daacb26bb74c66b6b8ad3433dcf291",
    "mcp-4b86cd362b9142bc8f2937b151177de7",
    "mcp-752ba3e84022405c87623da97963596a",
    "mcp-83f12ce7d50843a594250e6b3bd8ad25",
    "mcp-84457271670c42af8269fe88112f1a5f",
    "mcp-87183c0c1b5b48f0a0ade663495d700d",
    "mcp-9009cb0dcfe24574b135039f3208b51c",
    "mcp-927324d65bbd429a95816a2edda29894",
    "mcp-93cff555a4a2410a97ecd97034c689e8",
    "mcp-948b7b9a3f9e4df1be8805bb6e66c3e0",
    "mcp-95699d73b5274410a0d19c612d09a5b8",
    "mcp-99e0615c74f943ee98885c4657a0f60b",
    "mcp-a5b2e389296441f385fdf21df436813d",
    "mcp-a9af7253e78d40f08ca47c46eddc5062",
    "mcp-b9dbdfd2589b4c2a917563e5050ae5c8",
    "mcp-cce31ad2db754bad9a8614e5da43ed8a",
    "mcp-cf0f49861e064747a092d601459999b9",
    "mcp-d0b104bd1bea42a2b7de78b91f106ab0",
    "mcp-e158d3bf21b94eb2aee5e969301f4b90",
    "mcp-fbd322174ba940f29989c05321bf7a27",
    "mcp-fe6b7cb0e0df4d3c8f2001cfa3c19b26",
})


def _declared_answer(task_id: str) -> str:
    """The file the task declares as its artifact (task.toml)."""
    (path,) = tomllib.loads((TASKS / task_id / "task.toml").read_text())["artifacts"]
    return path


def _answer(outcome: dict) -> tuple[str | None, list[str]]:
    """The answer file's text as the launch result retained it, and why it is missing.

    The launch returns each declared artifact it found in `artifacts` and each it
    did not find in `missing_artifacts`; a command's text never stands for the file.
    """
    path = _declared_answer(outcome.get("task_id"))
    artifacts, missing = outcome.get("artifacts"), outcome.get("missing_artifacts")
    if not isinstance(artifacts, dict) or not isinstance(missing, list):
        if outcome.get("run_id") in RETAINED_PRE_ARTIFACT_RUN_IDS:
            # These named historical outcomes predate artifact capture. Their other
            # scenario assertions still apply.
            return None, []
        return None, ["the campaign launch does not record both artifacts and missing_artifacts"]
    if path in missing or path not in artifacts:
        return None, [f"the answer file {path} is not among the artifacts of the launch"]
    return artifacts[path], []


def acceptance(agent, outcome, trace, score, *, run_dir: Path | None = None,
               evidence_dir: Path | None = None) -> list[str]:
    """Check the outcome, recorded calls and trace included in the report."""
    failures = _outcome(outcome, "succeeded", 1.0) + _all_paired(trace) + _answer(outcome)[1]
    if agent == "claude-code" and not any(call["function_name"].startswith("mcp__filesystem__")
                                          for call, _ in calls(trace)):
        failures.append("Claude Code called no tool of the task's MCP server")
    return failures + _report_contains_trace(trace, score)


def _cut_by_cancellation(trace: dict) -> list[str]:
    """Mini issues the requests together and runs them in order.

    Only a suffix of the last agent step may have no recorded result. This
    tests shape alone. In an archive the native comparison below also rejects
    any lost or invented result, including one returned after the checkpoint.
    """
    steps = [step for step in trace["steps"] if step["source"] == "agent"]
    seen = set()
    failures = []
    for index, step in enumerate(steps):
        ids = [call["tool_call_id"] for call in step.get("tool_calls") or []]
        results = (step.get("observation") or {}).get("results") or []
        linked = [r["source_call_id"] for r in results if r.get("source_call_id") is not None]
        if len(set(ids)) != len(ids) or seen.intersection(ids):
            failures.append("duplicate call ID in cancelled run")
        seen.update(ids)
        returned = set(linked)
        if len(returned) != len(linked):
            failures.append("more than one result for a call on its step")
        elif returned.difference(ids):
            failures.append("result without a call on its step")
        elif returned != set(ids[:len(linked)]):
            failures.append("a call without a result precedes a call with one")
        elif linked != ids[:len(linked)]:
            failures.append("result order differs from call order")
        if index != len(steps) - 1 and len(linked) < len(ids):
            failures.append("calls without a result before the cancelled step")
    return failures


def _cancellation_prefix(agent: str, trace: dict, evidence_dir: Path | None,
                         run_dir: Path | None) -> list[str]:
    """The cancelled run keeps the prefix the driver observed before cancelling."""
    if (evidence_dir is None) != (run_dir is None):
        raise ValueError(
            "the cancellation prefix check needs the evidence and run directories together")
    if evidence_dir is None:
        # Records-only judging carries no native directories; the archived run
        # passes both and judges its prefix below.
        return []
    if agent == "mini-swe-agent":
        checkpoint_path = evidence_dir / "native-before-cancel.json"
        if not checkpoint_path.is_file():
            return ["the cancellation checkpoint is missing"]
        checkpoint = strict_loads(checkpoint_path.read_text())
        native_paths = sorted(run_dir.glob("harbor/*/agent/mini-swe-agent.trajectory.json"))
        if len(native_paths) != 1:
            return ["the native cancellation record is missing or ambiguous"]
        native = strict_loads(Path(native_paths[0]).read_text())
        prefix = checkpoint.get("messages") or []
        if not prefix:
            return ["the cancellation checkpoint is empty"]
        if not same_json(native.get("messages", [])[:len(prefix)], prefix):
            return ["the retained native messages do not keep the cancellation prefix"]
        # A pending request can acquire a result. A new request cannot be
        # justified by the saved checkpoint (test_live_interruption.py).
        if any(message.get("tool_calls") for message in native["messages"][len(prefix):]):
            return ["new call after the cancellation checkpoint"]
        try:
            compare_native(native, Trajectory.model_validate(trace))
        except (KeyError, TypeError, ValueError):
            return ["the cancelled trace does not preserve the native calls and results"]
        return []
    record_path = evidence_dir / "cancellation.json"
    if not record_path.is_file():
        return ["the Claude Code cancellation checkpoint is missing"]
    record = strict_loads(record_path.read_text())
    if not record.get("checkpoint_mcp_calls") or not record.get("checkpoint_completed_calls"):
        return ["the Claude Code cancellation checkpoint is empty"]
    recorded_calls = {call["tool_call_id"] for call, _ in calls(trace)}
    completed = {call["tool_call_id"] for call, contents in calls(trace) if contents}
    if not set(record.get("checkpoint_mcp_calls") or []) <= recorded_calls:
        return ["the retained trace lost a call from the cancellation checkpoint"]
    if not set(record.get("checkpoint_completed_calls") or []) <= completed:
        return ["the retained trace lost a completed result from the cancellation checkpoint"]
    return []


def cancellation(agent, outcome, trace, score, *, evidence_dir: Path | None = None,
                 run_dir: Path | None = None) -> list[str]:
    """The launch was cancelled and its retained trace records at least one executed call."""
    failures = []
    if outcome.get("error_type") != "CancelledError":
        failures.append(f"launch was not cancelled: {outcome.get('error_type')}")
    if outcome.get("trace_status") != "retained":
        failures.append("the outcome does not record a retained trace")
    failures += _cut_by_cancellation(trace) if agent == "mini-swe-agent" else _all_paired(trace)
    executed = [call for call, contents in calls(trace) if contents]
    if not executed:
        failures.append("the trace keeps no executed call")
    if agent == "mini-swe-agent":
        # The Mini driver can see requests before execution begins. Require
        # evidence of execution in the final record. A result may have arrived
        # after the checkpoint (tests/test_live_interruption.py, durable_calls).
        if not any(_executed_command(contents) for _, contents in calls(trace)):
            failures.append("expected an executed command in the cancelled run")
    elif not any(call["function_name"].startswith("mcp__filesystem__") for call in executed):
        failures.append("no MCP call completed before cancellation")
    if any(SUBMISSION in json.dumps(call["arguments"]) for call, _ in calls(trace)):
        failures.append("the cancelled run submitted")
    failures += _cancellation_prefix(agent, trace, evidence_dir, run_dir)
    return failures + _report_contains_trace(trace, score)


def verifier_failure(agent, outcome, trace, score, *, run_dir: Path | None = None,
                     evidence_dir: Path | None = None) -> list[str]:
    """The agent wrote the answer, and the verifier (missing a dependency) ended without a reward.

    Harbor then records a failed verification: no reward, `failure_cause` "verifier_failed",
    and a reward that is not valid. The retained controls predate this: their verifier
    scripts still wrote a reward of 0.0 when they crashed.
    """
    failures = _outcome(outcome, "failed", None) + _all_paired(trace)
    cause, valid = outcome.get("failure_cause"), outcome.get("reward_valid")
    if (cause, valid) != (FailureCause.VERIFIER_FAILED.value, False):
        failures.append(f"launch failure_cause and reward_valid are {(cause, valid)}, "
                        f"not {(FailureCause.VERIFIER_FAILED.value, False)}")
    text, missing = _answer(outcome)
    failures += missing
    if text is not None:
        task_id = outcome.get("task_id")
        expected = EXPECTED_ANSWER.get(task_id)
        if expected is None:
            failures.append(f"no answer is declared for task {task_id}")
        elif text.rstrip("\n") != expected:
            failures.append(f"the answer file holds {text!r}, but the task's verifier expects {expected!r}")
    return failures + _report_contains_trace(trace, score)


def _runtime_limit_witness(agent: str, run_dir: Path) -> list[str]:
    """The native evidence that the run reached its configured step or turn limit."""
    if agent == "mini-swe-agent":
        paths = sorted(run_dir.glob("harbor/*/agent/mini-swe-agent.trajectory.json"))
        if len(paths) != 1:
            return ["the Mini runtime-limit witness is missing or ambiguous"]
        native = strict_loads(paths[0].read_text())
        if (native.get("info") or {}).get("exit_status") == "LimitsExceeded":
            return []
        return ["the Mini record does not record LimitsExceeded as its exit status"]
    paths = sorted(run_dir.glob("harbor/*/agent/claude-code.txt"))
    if len(paths) != 1:
        return ["the Claude Code runtime-limit witness is missing or ambiguous"]
    events = [strict_loads(line) for _, line in console_lines(paths[0].read_text())[0]]
    if any(event.get("type") == "result" and event.get("is_error") is True
           and event.get("subtype") == "error_max_turns" for event in events):
        return []
    return ["the Claude Code record has no native error_max_turns result"]


def runtime_limit(agent, outcome, trace, score, *, run_dir: Path | None = None,
                  evidence_dir: Path | None = None) -> list[str]:
    """The run ended at its limit after an executed action, and the task failed."""
    failures = _outcome(outcome, "failed", 0.0) + _all_paired(trace)
    if agent == "mini-swe-agent":
        # A step limit of 1 lets the model's one message run, with every call that it holds, one or more (the driver's own
        # statement of the scenario, tests/test_runtime_exception_control.py:264-287): each must be a command that returned.
        if not calls(trace) or not all(_executed_command(contents) for _, contents in calls(trace)):
            failures.append("expected the commands of the one step before the step limit, each an executed command")
    elif not any(call["function_name"].startswith("mcp__filesystem__") and contents
                 for call, contents in calls(trace)):
        failures.append("no MCP call completed before the turn limit")
    if run_dir is not None:
        failures += _runtime_limit_witness(agent, run_dir)
    return failures + _report_contains_trace(trace, score)


def unavailable_model(agent, outcome, trace, score, *, run_dir: Path | None = None,
                      evidence_dir: Path | None = None) -> list[str]:
    """The nonexistent model id was refused: no model answered and no tool action ran."""
    failures = _outcome(outcome, "failed", 0.0)
    if not outcome.get("model", "").endswith("-nonexistent"):
        failures.append(f"the launch did not request the nonexistent model: {outcome.get('model')}")
    if calls(trace):
        failures.append("the trace records a tool call")
    if (trace.get("final_metrics") or {}).get("total_completion_tokens") != 0:
        failures.append("the trace records completion tokens")
    agent_steps = [step for step in trace["steps"] if step["source"] == "agent"]
    if agent == "mini-swe-agent":
        if agent_steps:
            failures.append("an agent step exists for the nonexistent model")
        if trace["agent"]["model_name"] != outcome.get("model"):
            failures.append(f"the trace names model {trace['agent']['model_name']!r}")
    else:
        requested = outcome.get("model", "").removeprefix("bedrock/")
        if not any(INVALID_MODEL_ERROR in str(step.get("message")) and requested in str(step.get("message"))
                   for step in agent_steps):
            failures.append("no agent step carries the provider's invalid-model error for the requested id")
    return failures + _report_contains_trace(trace, score)


def failed_launch_retrieval(agent, outcome, trace, score, *, run_dir: Path | None = None,
                            evidence_dir: Path | None = None) -> list[str]:
    """The launch failed before any trace existed, and no trace or score was invented."""
    failures = []
    if outcome.get("error_type") != "TrialFailedError":
        failures.append(f"the outcome does not record the failed launch: {outcome}")
    if trace is not None or score is not None:
        failures.append("a trace or score exists for a launch that never produced one")
    if run_dir is not None:
        if outcome.get("run_id") != run_dir.name:
            failures.append("the launch error names another run")
        causes = outcome.get("sub_exceptions") or []
        if not causes or any(not cause.get("type") or not cause.get("message") for cause in causes):
            failures.append("the launch error does not retain its underlying cause")
    return failures


# Every scenario takes the judging context; only the native-evidence checks
# read it. scenario_failures is the one dispatch site that carries it.
SCENARIOS = {
    "acceptance": acceptance, "repeated": acceptance, "cancellation": cancellation,
    "verifier-failure": verifier_failure, "runtime-limit": runtime_limit,
    "unavailable-model": unavailable_model, "failed-launch-retrieval": failed_launch_retrieval,
}


def scenario_failures(kind: str, agent: str, outcome: dict, trace: dict | None,
                      score: dict | None, *, run_dir: Path | None = None,
                      evidence_dir: Path | None = None) -> list[str]:
    """The statements of this control's scenario that its records contradict."""
    if kind != "failed-launch-retrieval" and (trace is None or score is None):
        return ["the control retains no trace or no score"]
    failures = []
    if trace is not None and trace["agent"]["name"] != agent:
        failures.append(f"the trace was recorded by {trace['agent']['name']}, not {agent}")
    if score is not None and score["trace_id"] != outcome.get("run_id"):
        failures.append("the score report names another run")
    return failures + SCENARIOS[kind](agent, outcome, trace, score,
                                      run_dir=run_dir, evidence_dir=evidence_dir)
