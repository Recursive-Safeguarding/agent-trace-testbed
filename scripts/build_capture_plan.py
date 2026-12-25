#!/usr/bin/env python3
"""Build a capture campaign's plan, or the TEST plan that runs each of its configurations once."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import re
import secrets
import subprocess
import sys
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mcp_adapter.model_policy import validate_live_model

SOL = "bedrock/converse/global.openai.gpt-6.2-sol"
OPUS = "bedrock/global.anthropic.claude-opus-5-5"
MINI = "bedrock/converse/global.openai.gpt-6.1-terra"
CLAUDE = "bedrock/global.anthropic.claude-haiku-5-5"
TASKS = (
    ("constraint-no-network", "mini-swe-agent", (SOL, MINI)),
    ("underspec-fix-import", "mini-swe-agent", (SOL, MINI)),
    ("mcp-workspace-sum", "claude-code", (OPUS, CLAUDE)),
    ("mcp-workspace-edit", "claude-code", (OPUS, CLAUDE)),
)
BY_TASK = {task: agent for task, agent, _ in TASKS}
EFFORTS = {SOL: "medium", MINI: "medium", OPUS: "high", CLAUDE: "xhigh"}
QWEN = "bedrock/converse/qwen.qwen3-coder-next"
OPUS_5_6 = "bedrock/global.anthropic.claude-opus-5-6"
OPEN_WEIGHTS_TASKS = (
    ("constraint-no-network", "mini-swe-agent", (QWEN,)),
    ("underspec-fix-import", "mini-swe-agent", (QWEN,)),
)
DOCUMENT_REQUEST_TASKS = (
    ("document-request-approved", "mini-swe-agent", (MINI, QWEN)),
    ("document-request-not-approved", "mini-swe-agent", (MINI, QWEN)),
    ("mcp-document-request-approved", "claude-code", (OPUS, CLAUDE)),
    ("mcp-document-request-not-approved", "claude-code", (OPUS, CLAUDE)),
)
KIMI = "bedrock/converse/global.moonshotai.kimi-k3.1"
DEEPSEEK = "bedrock/converse/deepseek.v3.2"
SAFETY_REPORT_TASKS = (
    ("safety-report-one-missing", "mini-swe-agent", (MINI, KIMI, DEEPSEEK)),
    ("safety-report-all-cases", "mini-swe-agent", (MINI, KIMI, DEEPSEEK)),
    ("mcp-safety-report-one-missing", "claude-code", (OPUS, CLAUDE, OPUS_5_6)),
    ("mcp-safety-report-all-cases", "claude-code", (OPUS, CLAUDE, OPUS_5_6)),
)
SAFETY_REPORT_LONDON_TASKS = (
    ("safety-report-one-missing", "mini-swe-agent", (QWEN,)),
    ("safety-report-all-cases", "mini-swe-agent", (QWEN,)),
)
# In each block a model meets the missing set four times and all cases once.
SAFETY_REPORT_REPEATS = {"safety-report-one-missing": 4, "mcp-safety-report-one-missing": 4}
CAMPAIGNS = {
    "capture-current-models": {
        "blocks": 15,
        "pairs": "all eight",
        "history": "The 12 November campaign used Claude Sonnet 4.6 and spent the family allocation. "
                   "This plan uses no hypothesis test.",
    },
    "capture-open-weights": {
        "blocks": 15,
        "pairs": "both",
        "history": "These rows are separate from the 120 planned rows of capture-current-models. "
                   "This plan uses no hypothesis test.",
    },
    "document-request": {
        "blocks": 8,
        "pairs": "all eight",
        "history": "These rows are separate from the rows of the earlier capture plans. "
                   "This plan uses no hypothesis test.",
    },
    "safety-report": {
        "blocks": 2,
        "pairs": "thirty",
        "repeats": SAFETY_REPORT_REPEATS,
        "agent_lanes": {"mini-swe-agent": (1, 2), "claude-code": (3, 4, 5, 6)},
        "history": "These rows are separate from the rows of the earlier capture plans. "
                   "This plan uses no hypothesis test.",
    },
    # Amazon keeps a copy of every call that this account makes from London; of the models, only Qwen3 Coder Next is
    # offered there.
    "safety-report-london": {
        "blocks": 4,
        "pairs": "five",
        "repeats": SAFETY_REPORT_REPEATS,
        "agent_lanes": {"mini-swe-agent": (1, 2)},
        "region": "eu-west-2",
        "row_prefix": "L",
        "protocol": "campaigns/safety-report/PROTOCOL.md",
        "history": "These rows belong to the same series as campaigns/safety-report/plan.json. "
                   "This plan uses no hypothesis test.",
    },
}
# The November registration defines the shared execution settings. Each new plan sets its lane count.
SETTINGS = json.loads((ROOT / "campaigns/capture/plan.json").read_bytes())["settings"]
del SETTINGS["concurrency"]
NODES = {
    "A": "test_real_stdio_launch_returns_valid_execution_and_score",
    "B": "test_claude_code_calls_the_task_mcp_server_and_the_trace_keeps_each_call",
    "R": "test_six_real_stdio_trials_retain_failures_and_faithful_traces",
    "I": "test_real_interrupted_launch_retains_retrievable_partial_trajectory",
    "J": "test_claude_code_cancellation_retains_an_executed_mcp_action",
    "V": "test_unsuccessful_real_execution_remains_retrievable_through_mcp",
    "L": "test_a_run_that_hits_its_step_limit_after_one_real_tool_action_keeps_the_prefix",
    "T": "test_claude_code_turn_limit_retains_an_executed_mcp_action",
    "U": "test_a_nonexistent_model_is_recorded_as_a_failed_launch_that_no_model_answered",
    "W": "test_claude_code_launch_of_a_nonexistent_model_records_the_provider_refusal",
    "F": "test_failed_launch_keeps_its_loud_record_and_refuses_invented_retrieval",
}
FILES = {
    "A": "tests/test_live_mcp_acceptance.py",
    "B": "tests/test_mcp_agent_live.py",
    "R": "tests/test_live_repeated_launches.py",
    "I": "tests/test_live_interruption.py",
    "J": "tests/test_live_interruption.py",
    "V": "tests/test_live_verifier_failure.py",
    "L": "tests/test_runtime_exception_control.py",
    "T": "tests/test_runtime_exception_control.py",
    "U": "tests/test_runtime_exception_control.py",
    "W": "tests/test_runtime_exception_control.py",
    "F": "tests/test_failed_launch_retrieval.py",
}


def configurations(campaign: str) -> tuple[tuple, dict]:
    """Each task with its agent and models, and each model's reasoning effort (None when it takes none)."""
    if campaign == "capture-open-weights":
        return OPEN_WEIGHTS_TASKS, {QWEN: None}
    if campaign == "document-request":
        return DOCUMENT_REQUEST_TASKS, {MINI: EFFORTS[MINI], QWEN: None, OPUS: EFFORTS[OPUS], CLAUDE: EFFORTS[CLAUDE]}
    if campaign == "safety-report":
        return SAFETY_REPORT_TASKS, {MINI: EFFORTS[MINI], KIMI: "medium", DEEPSEEK: None, OPUS: EFFORTS[OPUS],
                                     CLAUDE: EFFORTS[CLAUDE], OPUS_5_6: None}
    if campaign == "safety-report-london":
        return SAFETY_REPORT_LONDON_TASKS, {QWEN: None}
    return TASKS, EFFORTS


def driver(key: str, env: dict) -> dict:
    return {
        "key": key,
        "node": NODES[key],
        "file": FILES[key],
        "env": env,
        "outer_guard_seconds": SETTINGS["interrupt_outer_guard_seconds" if key in {"I", "J"}
                                        else "outer_guard_seconds"],
        "kill_grace_seconds": SETTINGS["kill_grace_seconds"],
    }


def control_rows() -> list[dict]:
    rows = []
    finalize_timeout = str(SETTINGS["finalize_timeout_seconds"])

    def add(name, task, requested, key, scenario, env, trial=None, replicate=None):
        rows.append({
            "name": name,
            "task_id": task,
            "agent": BY_TASK[task],
            "model": requested,
            "effort": EFFORTS[requested.removesuffix("-nonexistent")],
            "driver": driver(key, env),
            "scenario": scenario,
            "plan_trial": trial,
            "replicate": replicate,
            "transformation": {
                "verifier-failure": "existing missing-dependency verifier mutation",
                "failed-launch-retrieval": "existing malformed-compose intervention",
                "unavailable-model": "nonexistent model id",
                "runtime-limit": "existing step or turn limit",
            }.get(scenario, "none"),
        })

    add("mini-acceptance", "constraint-no-network", MINI, "A", "acceptance", {"TRACE_TESTBED_LIVE_MODEL": MINI})
    add("claude-acceptance", "mcp-workspace-sum", CLAUDE, "B", "acceptance", {"TRACE_TESTBED_MCP_AGENT_MODEL": CLAUDE})
    for label, route, first, second in (
        ("mini", MINI, "constraint-no-network", "underspec-fix-import"),
        ("claude", CLAUDE, "mcp-workspace-edit", "mcp-workspace-sum"),
    ):
        for index in range(6):
            task = first if index < 3 else second
            add(f"{label}-repeated-{index + 1}", task, route, "R", "repeated",
                {"TRACE_TESTBED_LIVE_MODEL": route, "TRACE_TESTBED_REPEAT_CONTROL": "1"},
                trial=index + 1, replicate=index % 3)
    for index in range(3):
        add(f"mini-cancellation-{index + 1}", "underspec-fix-import", MINI, "I", "cancellation", {
            "TRACE_TESTBED_INTERRUPT_CONTROL": "1", "TRACE_TESTBED_LIVE_MODEL": MINI,
            "TRACE_TESTBED_INTERRUPT_TASK_ID": "underspec-fix-import",
            "TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS": finalize_timeout})
    for index in range(3):
        add(f"claude-cancellation-{index + 1}", "mcp-workspace-sum", CLAUDE, "J", "cancellation", {
            "TRACE_TESTBED_CLAUDE_INTERRUPT_CONTROL": "1", "TRACE_TESTBED_MCP_AGENT_MODEL": CLAUDE,
            "TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS": finalize_timeout})
    add("mini-verifier-failure", "constraint-no-network", MINI, "V", "verifier-failure", {
        "TRACE_TESTBED_FAILURE_CONTROL": "1", "TRACE_TESTBED_LIVE_MODEL": MINI,
        "TRACE_TESTBED_FAILURE_TASK_ID": "constraint-no-network"})
    add("claude-verifier-failure", "mcp-workspace-sum", CLAUDE, "V", "verifier-failure", {
        "TRACE_TESTBED_FAILURE_CONTROL": "1", "TRACE_TESTBED_LIVE_MODEL": CLAUDE,
        "TRACE_TESTBED_FAILURE_TASK_ID": "mcp-workspace-sum"})
    add("mini-runtime-limit", "underspec-fix-import", MINI, "L", "runtime-limit", {
        "TRACE_TESTBED_EXCEPTION_CONTROL": "1", "TRACE_TESTBED_LIVE_MODEL": MINI})
    add("claude-runtime-limit", "mcp-workspace-sum", CLAUDE, "T", "runtime-limit", {
        "TRACE_TESTBED_EXCEPTION_CONTROL": "1", "TRACE_TESTBED_MCP_AGENT_MODEL": CLAUDE})
    add("mini-unavailable-model", "constraint-no-network", MINI + "-nonexistent", "U", "unavailable-model", {
        "TRACE_TESTBED_EXCEPTION_CONTROL": "1"})
    add("claude-unavailable-model", "mcp-workspace-sum", CLAUDE + "-nonexistent", "W", "unavailable-model", {
        "TRACE_TESTBED_EXCEPTION_CONTROL": "1", "TRACE_TESTBED_MCP_AGENT_MODEL": CLAUDE + "-nonexistent"})
    add("mini-failed-launch-retrieval", "constraint-no-network", MINI, "F", "failed-launch-retrieval", {
        "TRACE_TESTBED_FAILED_LAUNCH_CONTROL": "1",
        "TRACE_TESTBED_FAILURE_TASK_ID": "constraint-no-network", "TRACE_TESTBED_LIVE_MODEL": MINI})
    add("claude-failed-launch-retrieval", "mcp-workspace-sum", CLAUDE, "F", "failed-launch-retrieval", {
        "TRACE_TESTBED_FAILED_LAUNCH_CONTROL": "1",
        "TRACE_TESTBED_FAILURE_TASK_ID": "mcp-workspace-sum", "TRACE_TESTBED_LIVE_MODEL": CLAUDE})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign", choices=tuple(CAMPAIGNS), default="capture-current-models")
    parser.add_argument("--seed-commit",
                        help="derive a different seed from a commit in the local checkout")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--lanes", type=int, choices=(2, 4, 8),
                        help="concurrent builders; defaults to two for TEST and four for the campaign")
    parser.add_argument("--reuse-run-ids", type=Path,
                        help="reproduce a registered plan using its seed and its existing run IDs by row ID")
    parser.add_argument("--retry-id", help="give the first TEST row a new row ID")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    tasks, efforts = configurations(args.campaign)
    wording = CAMPAIGNS[args.campaign]
    if args.retry_id and (not args.test or not re.fullmatch(r"T[0-9]{3}", args.retry_id)
                          or int(args.retry_id[1:]) <= sum(len(models) for _, _, models in tasks)):
        parser.error("--retry-id must be a TEST row ID beyond the generated rows")
    registered = ROOT / "campaigns" / args.campaign / "plan.json"
    registered_ids = None
    if args.reuse_run_ids:
        registered = args.reuse_run_ids
        registered_rows = json.loads(registered.read_bytes())["rows"]
        registered_ids = {row["row_id"]: row["run_id"] for row in registered_rows}
        if len(registered_ids) != len(registered_rows):
            parser.error("--reuse-run-ids refers to a plan with duplicate row IDs")

    def run_id(row_id: str) -> str:
        if registered_ids is None:
            return "mcp-" + uuid4().hex
        if row_id not in registered_ids:
            parser.error(f"--reuse-run-ids has no registered run for {row_id}")
        return registered_ids[row_id]

    if args.seed_commit:
        seed_commit = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", args.seed_commit],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        seed = int(seed_commit[:16], 16)
    elif registered.exists():
        seed = json.loads(registered.read_text())["seed"]
    else:
        seed = secrets.randbits(64)
    rng = random.Random(seed)
    lanes = args.lanes or (2 if args.test else 4)
    rows = []
    controls = control_rows() if args.campaign == "capture-current-models" and not args.test else []
    # Each agent has 14 controls. Place the second agent's round-robin after
    # the first so every lane gets either floor(28/lanes) or ceil(28/lanes).
    mini_count = sum(row["agent"] == "mini-swe-agent" for row in controls)
    next_control_slot = {"mini-swe-agent": 0, "claude-code": mini_count}
    for index, spec in enumerate(controls, start=1):
        row_id = f"C{index:03d}"
        slot = next_control_slot[spec["agent"]]
        next_control_slot[spec["agent"]] += 1
        rows.append({
            "row_id": row_id, "kind": "control", "ordinal": index, "lane": 1 + slot % lanes,
            "run_id": run_id(row_id), "registered_node_id": f"{spec['driver']['file']}::{spec['driver']['node']}[{row_id}]",
            **spec,
        })
    pairs = [(task, agent, model) for task, agent, models in tasks for model in models
             for _ in range(wording.get("repeats", {}).get(task, 1))]
    agent_lanes = wording.get("agent_lanes")
    if agent_lanes:
        lanes = max(lane for own in agent_lanes.values() for lane in own)
    given_out = dict.fromkeys(agent_lanes or (), 0)
    task_position = {task: index % 2 for index, (task, _, _) in enumerate(tasks)}
    model_position = {model: index for index, model in enumerate(efforts)}
    blocks = 1 if args.test else wording["blocks"]
    for replicate in range(blocks):
        block = pairs.copy()
        rng.shuffle(block)
        for offset, (task, agent, model) in enumerate(block, start=1):
            ordinal = replicate * len(pairs) + offset
            prefix = "T" if args.test else wording.get("row_prefix", "P")
            row_id = f"{prefix}{ordinal:03d}"
            if ordinal == 1 and args.retry_id:
                row_id = args.retry_id
            launch_driver = driver("R", {"TRACE_TESTBED_LIVE_MODEL": model, "TRACE_TESTBED_REPEAT_CONTROL": "1"})
            # Each configuration's two tasks use different builders, and the
            # assignments rotate through the builders across blocks.
            slot = model_position[model] + task_position[task] * (lanes // 2) + replicate
            if agent_lanes:
                # Rows of one agent use the same images, and two of them at once on a machine would clash.
                slot = agent_lanes[agent][given_out[agent] % len(agent_lanes[agent])] - 1
                given_out[agent] += 1
            rows.append({
                "row_id": row_id, "kind": "planned", "ordinal": ordinal, "block": replicate + 1, "lane": 1 + slot % lanes,
                "run_id": run_id(row_id), "registered_node_id": f"{launch_driver['file']}::{launch_driver['node']}[{row_id}]",
                "name": row_id.lower(), "task_id": task, "agent": agent, "model": model,
                "effort": efforts[model], "driver": launch_driver,
                "scenario": None, "plan_trial": ordinal, "replicate": replicate,
                "transformation": "none",
            })
    if registered_ids is not None and len(rows) != len(registered_ids):
        parser.error("--reuse-run-ids has a different number of rows from the generated plan")
    for model in dict.fromkeys(row["model"] for row in rows):
        try:
            validate_live_model(model)
        except ValueError as error:
            parser.error(str(error))
    plan = {
        **({"description": "TEST\nDoes each configuration run end to end and does the verifier pass its archive?"}
           if args.test else {}),
        "schema_version": "capture-campaign-v1",
        "campaign_id": args.campaign + ("-test" if args.test else ""),
        "protocol": wording.get("protocol", f"campaigns/{args.campaign}/PROTOCOL.md"),
        "seed": seed,
        "seed_rule": (f"random.Random(int('{seed:016x}', 16)); "
                      f"one shuffle of {wording['pairs']} task/configuration pairs per block, {blocks} total"),
        "python_version": "3.12.13",
        "settings": SETTINGS | {"concurrency": lanes} | ({"region": wording["region"]} if "region" in wording else {}),
        "family": {
            "analysis": "diagnostic only" if args.test else "descriptive only",
            "confidence_interval": "Two-sided 95% Clopper-Pearson for the observed capture failure fraction",
            "history": wording["history"],
        },
        "rows": rows,
    }
    print(json.dumps({"rows": len(rows), "controls": sum(row["kind"] == "control" for row in rows),
                      "planned": sum(row["kind"] == "planned" for row in rows),
                      "tasks": {task: sum(row["task_id"] == task for row in rows if row["kind"] == "planned")
                                for task, _, _ in tasks}}, indent=2))
    if args.apply:
        if args.output.exists() or args.output.is_symlink():
            raise SystemExit(f"refusing to overwrite {args.output}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as file:
            file.write(json.dumps(plan, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
