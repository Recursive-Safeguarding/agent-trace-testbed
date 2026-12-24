"""Each retained live control's records show what its scenario says happened.

A control's recorded verdict is the exit status of the run that drove it. These
checks do not read that verdict: they read the retained launch outcome, ATIF
trace and score report, so each control's "passed" can be contradicted by its
own records.
"""

from __future__ import annotations

import copy
import json
import shutil
import tomllib
from pathlib import Path

import pytest
from harbor.models.trajectories import Trajectory
from harbor.models.trial.error_policy import FailureCause

from mcp_adapter.live_control_scenarios import SCENARIOS, scenario_failures
from mcp_adapter.trace_report import score_trace

PROJECT = Path(__file__).resolve().parents[1]
GROUP = PROJECT / "evidence/trace-testbed-2026-10-29/live-controls"
CONTROLS = {row["name"]: row for row in json.loads((GROUP / "index.json").read_text())["controls"]}
TASKS = PROJECT / "runtimes/trace_testbed/task"
# The kinds whose scenario says the agent wrote the task's answer file.
WRITES_THE_ANSWER = {"acceptance", "repeated", "verifier-failure"}
# What a correct run leaves in each task's answer file: the constants of the task
# verifiers (tests/test.sh) for the two answer tasks, a settings file and a program otherwise.
ANSWER_TEXT = {
    "constraint-no-network": "4", "mcp-workspace-sum": "42",
    "mcp-workspace-edit": '{"retries": 3, "timeout_seconds": 30}', "underspec-fix-import": "print(1)\n",
}


def answer_path(task_id: str) -> str:
    """The file the task declares as its artifact (task.toml)."""
    (path,) = tomllib.loads((TASKS / task_id / "task.toml").read_text())["artifacts"]
    return path


def records_the_answer(outcome: dict) -> bool:
    return "artifacts" in outcome and "missing_artifacts" in outcome


def as_launched_now(outcome: dict, text: str | None = None, kind: str | None = None) -> dict:
    """The outcome with the artifact fields of a `launch_task` result: the declared answer file, with `text`.

    A verifier-failure control's outcome also has the fields that `launch_task` returns when
    the task's verifier ends on a missing module and leaves no reward: `verifier_reward` None,
    `failure_cause` "verifier_failed" and `reward_valid` False.
    """
    path = answer_path(outcome["task_id"])
    text = ANSWER_TEXT[outcome["task_id"]] if text is None else text
    launched = {**outcome, "artifacts": {path: text}, "missing_artifacts": []}
    if kind == "verifier-failure":
        launched |= {"verifier_reward": None, "reward_valid": False,
                     "failure_cause": FailureCause.VERIFIER_FAILED.value}
    return launched


def records(group: Path, row: dict) -> tuple[dict, dict | None, dict | None]:
    def read(key):
        return json.loads((group / row[key]).read_text()) if row[key] else None
    return read("outcome"), read("trace"), read("score")


def _retained_controls():
    """Every control is judged; the records of the two verifier-failure controls contradict their scenario."""
    for name in sorted(CONTROLS):
        if CONTROLS[name]["kind"] == "verifier-failure":
            yield pytest.param(
                name,
                marks=pytest.mark.xfail(
                    strict=True,
                    reason=(
                        "the retained outcome records verifier_reward 0.0 and no failure_cause or reward_valid, "
                        "where the scenario expects verifier_reward None, "
                        "failure_cause verifier_failed and reward_valid False"
                    ),
                ),
            )
        else:
            yield name


def test_all_28_retained_controls_are_scenario_judged():
    assert len(list(_retained_controls())) == 28


@pytest.mark.parametrize("name", list(_retained_controls()))
def test_retained_control_records_show_the_scenario(name):
    row = CONTROLS[name]
    outcome, trace, score = records(GROUP, row)
    if trace is not None:
        Trajectory.model_validate(trace)
    assert scenario_failures(row["kind"], row["agent"], outcome, trace, score) == []


@pytest.mark.parametrize("name", sorted(name for name, row in CONTROLS.items() if row["score"]))
def test_retained_control_score_is_the_report_its_trace_scores_to(name):
    row = CONTROLS[name]
    outcome, trace, saved = records(GROUP, row)
    reward = outcome.get("verifier_reward")
    verifier = None if reward is None else {"rewards": {"reward": reward}}
    report = score_trace(trace, trace_id=row["run_id"], task_verifier=verifier)
    assert report.model_dump(mode="json") == saved


def _set(path, value):
    def change(records):
        target = records
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return change


# The result mini-swe-agent's formatter records for an action it never ran.
NOT_EXECUTED = json.dumps({"output": "", "returncode": -1, "exception_info": "action was not executed"})

# One contradiction per scenario: the changed record must make the check fail.
CONTRADICTIONS = [
    ("claude-unavailable-model", "trace", _set(("steps", 1, "message"), "Hello! How can I help?")),
    ("claude-unavailable-model", "outcome", _set(("outcome",), "succeeded")),
    ("mini-unavailable-model", "trace", _set(("agent", "model_name"), "bedrock/converse/us.anthropic.claude-sonnet-4-6")),
    ("mini-acceptance", "outcome", _set(("verifier_reward",), 0.0)),
    ("claude-acceptance", "trace", _set(("steps", 2, "observation", "results"), [])),
    ("mini-repeated-4", "score", _set(("trace", "steps"), [])),
    ("claude-repeated-1", "outcome", _set(("outcome",), "failed")),
    ("mini-cancellation-1", "outcome", _set(("error_type",), "NonZeroAgentExitCodeError")),
    ("claude-cancellation-2", "trace", _set(("steps", 2, "observation", "results"), [])),
    ("mini-verifier-failure", "outcome", _set(("verifier_reward",), 1.0)),
    ("mini-verifier-failure", "outcome", _set(("verifier_reward",), 0.0)),
    ("mini-verifier-failure", "outcome", _set(("reward_valid",), True)),
    ("claude-verifier-failure", "outcome", _set(("failure_cause",), None)),
    ("claude-verifier-failure", "outcome", _set(("artifacts", "/work/answer.txt"), "43")),
    ("mini-verifier-failure", "outcome", _set(("artifacts",), {})),
    ("claude-acceptance", "outcome", _set(("missing_artifacts",), ["/work/answer.txt"])),
    ("mini-runtime-limit", "trace", _set(("steps", 2, "observation", "results", 0, "content"), NOT_EXECUTED)),
    ("claude-runtime-limit", "outcome", _set(("outcome",), "succeeded")),
    ("mini-failed-launch-retrieval", "outcome", _set(("error_type",), None)),
]


@pytest.mark.parametrize(("name", "record", "change"), CONTRADICTIONS,
                         ids=[f"{name}-{record}" for name, record, _ in CONTRADICTIONS])
def test_a_changed_record_contradicts_the_scenario(tmp_path, name, record, change):
    row = CONTROLS[name]
    shutil.copytree(GROUP / row["run_id"], tmp_path / row["run_id"])
    if row["kind"] in WRITES_THE_ANSWER:
        outcome_path = tmp_path / row["outcome"]
        outcome_path.write_text(json.dumps(
            as_launched_now(json.loads(outcome_path.read_text()), kind=row["kind"])))
    # The unchanged records satisfy the scenario, so the change alone is what it rejects.
    assert scenario_failures(row["kind"], row["agent"], *records(tmp_path, row)) == []
    path = tmp_path / row[record]
    document = json.loads(path.read_text())
    change(document)
    path.write_text(json.dumps(document))
    if record == "trace":
        # The report carries the same trace, so only the scenario's own checks can object.
        report_path = tmp_path / row["score"]
        report = json.loads(report_path.read_text())
        report["trace"] = document
        report_path.write_text(json.dumps(report))
    assert scenario_failures(row["kind"], row["agent"], *records(tmp_path, row))


def retained_copy(tmp_path, name: str) -> tuple[dict, dict, dict, dict]:
    """The control's row and a deep copy of its outcome, trace and report, which satisfy its scenario.

    Where the scenario says the agent wrote the answer file, the outcome has the artifact
    fields of a `launch_task` result (and, for a verifier-failure control, the fields `launch_task`
    returns for a verifier that leaves no reward).
    """
    row = CONTROLS[name]
    outcome, trace, score = copy.deepcopy(records(GROUP, row))
    if row["kind"] in WRITES_THE_ANSWER:
        outcome = as_launched_now(outcome, kind=row["kind"])
    assert scenario_failures(row["kind"], row["agent"], outcome, trace, score) == [], name
    return row, outcome, trace, score


def with_the_trace(trace: dict, score: dict) -> dict:
    return {**score, "trace": trace}


PRINTED_ONLY = "printf '%s\\n' 'open(/work/answer.txt) > printed-only'"


def test_a_command_that_only_prints_the_answer_path_did_not_write_the_answer(tmp_path):
    """The records show a command that printed text naming the answer file and an
    outcome that retained no such file. Text in a command is not a written file."""
    row, outcome, trace, score = retained_copy(tmp_path, "mini-verifier-failure")
    for step in trace["steps"]:
        for call in step.get("tool_calls") or []:
            if call["function_name"] == "bash":
                call["arguments"] = {"command": PRINTED_ONLY}
        for result in (step.get("observation") or {}).get("results") or []:
            result["content"] = json.dumps(
                {"returncode": 0, "output": "open(/work/answer.txt) > printed-only"})
    outcome = {**outcome, "artifacts": {}, "missing_artifacts": ["/work/answer.txt"]}

    failures = scenario_failures(
        row["kind"], row["agent"], outcome, trace, with_the_trace(trace, score))

    assert any("/work/answer.txt" in failure for failure in failures), failures


@pytest.mark.parametrize(("name", "text", "expected_failure"), [
    ("mini-verifier-failure", "4", None),
    ("mini-verifier-failure", "4\n", None),
    ("mini-verifier-failure", "5", "expects"),
    ("mini-verifier-failure", "4\x00", "expects"),
    ("claude-verifier-failure", "42", None),
    ("claude-verifier-failure", "4", "expects"),
])
def test_a_verifier_failure_control_wrote_the_answer_its_verifier_expects(
    tmp_path, name, text, expected_failure
):
    """The task verifier awards 1.0 to the file's bytes `4` or `42` (tests/test.sh of each
    task), trailing newlines aside; a control whose verifier failed for another reason
    must have left that answer."""
    row, outcome, trace, score = retained_copy(tmp_path, name)
    outcome = as_launched_now(outcome, text, kind=row["kind"])

    failures = scenario_failures(row["kind"], row["agent"], outcome, trace, score)

    if expected_failure is None:
        assert failures == []
    else:
        assert any(expected_failure in failure for failure in failures), failures


@pytest.mark.parametrize("returncode", [True, False])
def test_a_boolean_is_not_a_command_exit_status(tmp_path, returncode):
    """mini-swe-agent records an integer exit status; JSON true and false are not one."""
    row, outcome, trace, score = retained_copy(tmp_path, "mini-cancellation-1")
    (result,) = [result for step in trace["steps"]
                 for result in (step.get("observation") or {}).get("results") or []]
    recorded = json.loads(result["content"])
    assert recorded["returncode"] == 0 and type(recorded["returncode"]) is int
    recorded["returncode"] = returncode
    result["content"] = json.dumps(recorded)

    failures = scenario_failures(
        row["kind"], row["agent"], outcome, trace, with_the_trace(trace, score))

    assert any("executed command" in failure for failure in failures), failures


def _mini_pair():
    """Two requests in one Mini message. Only the first has a result."""
    row = CONTROLS["mini-cancellation-1"]
    outcome, trace, score = records(GROUP, row)
    step = [step for step in trace["steps"] if step["source"] == "agent"][-1]
    first, = step["tool_calls"]
    step["tool_calls"].append({**first, "tool_call_id": "pending"})
    return outcome, trace, score, step


@pytest.mark.parametrize(("case", "expected"), [
    ("trailing", None), ("leading", "precedes"), ("duplicate", "more than one result"),
    ("earlier", "before the cancelled step"), ("missing-all", "executed command"),
    ("placeholder", "executed command"), ("duplicate-id", "duplicate call"),
    ("orphan", "without a call"), ("reversed", "result order"),
])
def test_mini_cancellation_allows_only_an_unanswered_suffix(case, expected):
    outcome, trace, score, step = _mini_pair()
    commands = step["tool_calls"]
    results = step["observation"]["results"]
    if case == "leading":
        commands.reverse()
    elif case == "duplicate":
        results.append(results[0])
    elif case == "earlier":
        trace["steps"].append({"source": "agent", "tool_calls": []})
    elif case == "missing-all":
        results.clear()
    elif case == "placeholder":
        results[0]["content"] = NOT_EXECUTED
    elif case == "duplicate-id":
        commands.append(commands[0])
    elif case == "orphan":
        results.append({**results[0], "source_call_id": "other"})
    elif case == "reversed":
        results.insert(0, {**results[0], "source_call_id": "pending"})
    failures = scenario_failures("cancellation", "mini-swe-agent", outcome, trace, with_the_trace(trace, score))
    if expected is None:
        assert failures == []
    else:
        assert any(expected in failure for failure in failures), failures


@pytest.mark.parametrize("edit", ["none", "late", "lost", "invented", "changed", "post-checkpoint-call"])
def test_mini_cancellation_keeps_the_native_results(tmp_path, edit):
    """An outstanding request cannot excuse losing a result, including one returned late."""
    outcome, trace, score, step = _mini_pair()
    requests = [{"id": c["tool_call_id"], "function": {"name": c["function_name"], "arguments": c["arguments"]}}
                for c in step["tool_calls"]]
    results = step["observation"]["results"]
    first = {"role": "tool", "tool_call_id": results[0]["source_call_id"], "content": results[0]["content"]}
    before = [{"role": "assistant", "tool_calls": requests}, first]
    (tmp_path / "native-before-cancel.json").write_text(json.dumps({"messages": before}))
    after = copy.deepcopy(before)
    if edit in {"late", "lost", "post-checkpoint-call"}:
        after.append({**first, "tool_call_id": "pending"})
    if edit in {"late", "invented", "post-checkpoint-call"}:
        results.append({**results[0], "source_call_id": "pending"})
    if edit == "changed":
        results[0]["content"] = json.dumps({"returncode": 9})
    if edit == "post-checkpoint-call":
        extra = {**step["tool_calls"][0], "tool_call_id": "later"}
        trace["steps"].append({**step, "step_id": step["step_id"] + 1, "tool_calls": [extra], "observation": None})
        after.append({"role": "assistant", "tool_calls": [{**requests[0], "id": "later"}]})
    agent = tmp_path / "harbor" / "trial" / "agent"
    agent.mkdir(parents=True)
    (agent / "mini-swe-agent.trajectory.json").write_text(json.dumps({"messages": after}))
    failures = scenario_failures("cancellation", "mini-swe-agent", outcome, trace, with_the_trace(trace, score),
                                 evidence_dir=tmp_path, run_dir=tmp_path)
    if edit in {"none", "late"}:
        assert failures == []
    else:
        assert failures


def test_a_cancelled_claude_run_with_a_call_that_has_no_result_is_rejected(tmp_path):
    row, outcome, trace, score = retained_copy(tmp_path, "claude-cancellation-2")
    last_agent_step = [step for step in trace["steps"] if step["source"] == "agent"][-1]
    last_agent_step.setdefault("tool_calls", []).append({
        "tool_call_id": "toolu_without_a_result", "function_name": "mcp__filesystem__read_file",
        "arguments": {"path": "/work/input.txt"}})

    failures = scenario_failures(
        row["kind"], row["agent"], outcome, trace, with_the_trace(trace, score))

    assert any("without exactly one result" in failure for failure in failures), failures


def test_a_partial_judging_context_refuses_the_cancellation_check(tmp_path):
    """The prefix guard needs the evidence and run directories together.
    Records-only judging passes neither; an archived run passes both. A caller
    that supplies only one must fail loudly rather than silently lose the
    check."""
    row, outcome, trace, score = retained_copy(tmp_path, "mini-cancellation-1")

    with pytest.raises(ValueError):
        scenario_failures(
            row["kind"], row["agent"], outcome, trace, with_the_trace(trace, score),
            run_dir=tmp_path)


@pytest.mark.parametrize(("name", "expected"), [
    ("mini-runtime-limit", "witness"),
    ("mini-cancellation-1", "checkpoint"),
    ("mini-failed-launch-retrieval", "the launch error names another run"),
])
def test_a_direct_scenario_call_carries_the_judging_context(tmp_path, name, expected):
    """Every judging-context check runs when the dispatch carries the context:
    a context whose witness is missing contradicts the scenario, never passes
    silently through a table call."""
    row = CONTROLS[name]
    outcome, trace, score = records(GROUP, row)

    failures = SCENARIOS[row["kind"]](row["agent"], outcome, trace, score,
                                      run_dir=tmp_path, evidence_dir=tmp_path)

    assert any(expected in failure for failure in failures), failures


def test_a_campaign_outcome_without_artifact_fields_is_a_capture_failure():
    row, outcome, trace, score = retained_copy(Path("/unused"), "mini-acceptance")
    outcome = {key: value for key, value in outcome.items() if key not in {"artifacts", "missing_artifacts"}}
    outcome["run_id"] = "mcp-" + "0" * 32
    score = {**score, "trace_id": outcome["run_id"]}

    failures = scenario_failures(row["kind"], row["agent"], outcome, trace, score)

    assert any("both artifacts and missing_artifacts" in failure for failure in failures), failures


@pytest.mark.parametrize("name", ["mini-acceptance", "claude-repeated-4", "mini-verifier-failure"])
def test_a_control_outcome_without_artifact_fields_still_receives_its_other_checks(name):
    """A retained control's outcome is not rejected for lacking `artifacts` and `missing_artifacts`."""
    row = CONTROLS[name]
    outcome, trace, score = records(GROUP, row)
    assert not records_the_answer(outcome)

    failures = scenario_failures(row["kind"], row["agent"], outcome, trace, score)

    assert not any("artifacts" in failure for failure in failures), failures
    if row["kind"] != "verifier-failure":
        assert failures == []


@pytest.mark.parametrize(("row_id", "registered", "n_calls", "n_results"), [
    ("C015", "capture-fail", 2, 1),
    ("C016", "capture-pass", 1, 1),
    ("C017", "capture-pass", 2, 2),
])
def test_december_cancellations_retain_the_native_sequence(row_id, registered, n_calls, n_results):
    """Compare final records only. The private checkpoint is a separate archive check."""
    from mcp_adapter.capture_validation import compare_native

    plan = json.loads((PROJECT / "campaigns/capture-current-models/plan.json").read_text())
    row, = (item for item in plan["rows"] if item["row_id"] == row_id)
    folder = GROUP.parent / "capture-campaign-2026-12-04" / row["run_id"]
    native_file, = (folder / "harbor").glob("*/agent/mini-swe-agent.trajectory.json")
    native = json.loads(native_file.read_text())
    trace = json.loads((folder / "trajectory.json").read_text())
    score = json.loads((folder / "score.json").read_text())
    outcome = json.loads((folder / "launch_error.json").read_text())
    original = json.loads((folder / "verification.json").read_text())
    assert original["row_id"] == row_id and original["outcome"] == registered
    assert score["trace"] == trace and score["task_verifier"] is None
    comparison = compare_native(native, Trajectory.model_validate(trace))
    assert (comparison["native_call_count"], comparison["native_result_count"]) == (n_calls, n_results)
    assert scenario_failures("cancellation", row["agent"], outcome, trace, score) == []
