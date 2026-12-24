#!/usr/bin/env python3
"""Plan-first capture counts and the interval specified by the campaign.

SciPy supplies the exact binomial intervals. The campaign plan determines
which rows and intervals to report.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from scipy.stats import binomtest

from mcp_adapter.capture_plan import NonlaunchRecord
from mcp_adapter.json_files import write_json_atomically


OUTCOMES = ("capture-pass", "capture-fail", "not-started")
KINDS = ("planned", "control")


def upper_bound(failures: int, assessable: int, alpha: float) -> float | None:
    if assessable == 0:
        return None
    return binomtest(failures, assessable, alternative="less").proportion_ci(
        confidence_level=1 - alpha, method="exact").high


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--verification", type=Path, action="append", required=True)
    parser.add_argument("--nonlaunch", type=Path, action="append", default=[])
    parser.add_argument("--intent-dir", type=Path,
                        help="operator row-intents directory; required with --nonlaunch")
    parser.add_argument("--registration", type=Path,
                        help="source-and-plan registration; required except for diagnostic-only reports")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan_sha256 = hashlib.sha256(args.plan.read_bytes()).hexdigest()
    plan = json.loads(args.plan.read_text())
    family = plan["family"]
    analysis = family.get("analysis")
    descriptive = analysis in {"descriptive only", "diagnostic only"}
    if not descriptive and args.registration is None:
        parser.error("--registration is required for the one-sided registered report")
    if analysis == "descriptive only" and args.registration is None:
        parser.error("--registration is required for descriptive campaign reports")
    registration = json.loads(args.registration.read_text()) if args.registration else None
    if registration is not None and registration.get("plan_sha256") != plan_sha256:
        raise ValueError("registration plan_sha256 differs from the plan being reported")
    planned_ids = set()
    for row in plan["rows"]:
        if row["kind"] not in KINDS:
            raise ValueError(f"plan row {row['row_id']} has unknown kind {row['kind']}")
        if row["row_id"] in planned_ids:
            raise ValueError(f"the plan holds row {row['row_id']} twice")
        planned_ids.add(row["row_id"])
    verdicts = {}
    for path in args.verification:
        verdict = json.loads(path.read_text())
        if verdict["row_id"] not in planned_ids:
            raise ValueError(f"verification names unknown row_id {verdict['row_id']}")
        if verdict["outcome"] not in OUTCOMES:
            raise ValueError(f"verification has unknown outcome {verdict['outcome']}")
        if verdict["row_id"] in verdicts:
            raise ValueError(f"two verification results for {verdict['row_id']}")
        if verdict.get("plan_sha256") != plan_sha256:
            raise ValueError(f"verification plan_sha256 differs for {verdict['row_id']}")
        verdicts[verdict["row_id"]] = verdict

    nonlaunches = {}
    for path in args.nonlaunch:
        record = NonlaunchRecord.model_validate_json(path.read_bytes()).model_dump()
        if record["row_id"] not in planned_ids:
            raise ValueError(f"nonlaunch names unknown row_id {record['row_id']}")
        if record["row_id"] in nonlaunches:
            raise ValueError(f"two nonlaunch records for {record['row_id']}")
        if (verdict := verdicts.get(record["row_id"])) is not None and verdict["outcome"] != "not-started":
            raise ValueError(f"nonlaunch and verification both exist for {record['row_id']}")
        nonlaunches[record["row_id"]] = record

    if nonlaunches:
        if args.intent_dir is None or not args.intent_dir.is_dir():
            raise ValueError("nonlaunch records require the dispatch intent directory")
        for row_id in nonlaunches:
            intent = args.intent_dir / f"{row_id}.json"
            if intent.exists() or intent.is_symlink():
                raise ValueError(f"nonlaunch conflicts with dispatch intent for {row_id}")

    source_commits = {verdict.get("source_commit") for verdict in verdicts.values()}
    if None in source_commits:
        raise ValueError("verification results are missing source_commit")
    if len(source_commits) != 1:
        raise ValueError("verification results have different source_commit values")
    if registration is not None and source_commits != {registration["commit"]}:
        raise ValueError("verification source_commit differs from the registered commit")

    rows = []
    for row in plan["rows"]:
        verdict = verdicts.get(row["row_id"])
        if verdict is None:
            if row["row_id"] in nonlaunches:
                verdict = nonlaunches[row["row_id"]] | {"outcome": "not-started"}
            else:
                verdict = {
                    "outcome": "incomplete",
                    "reason": "no verification or affirmative nonlaunch record returned",
                }
        elif verdict["outcome"] == "not-started" and row["row_id"] not in nonlaunches:
            verdict = {
                "outcome": "incomplete",
                "reason": "not-started verdict lacks its affirmative nonlaunch record",
            }
        report_row = {key: row[key] for key in ("row_id", "kind", "task_id", "agent", "model")} | {
            "outcome": verdict["outcome"], "reason": verdict.get("reason")}
        if "effort" in row:
            report_row["effort"] = row["effort"]
        rows.append(report_row)
    incomplete_rows = [row["row_id"] for row in rows if row["outcome"] == "incomplete"]
    ordinary = [row for row in rows if row["kind"] == "planned"]
    counts = Counter(row["outcome"] for row in ordinary)
    assessable = counts["capture-pass"] + counts["capture-fail"]

    def interval_fields(outcomes: Counter) -> dict:
        failures = outcomes["capture-fail"]
        assessable = outcomes["capture-pass"] + failures
        if not descriptive:
            return {"upper_failure_limit": None if incomplete_rows else upper_bound(
                failures, assessable, family["alpha"])}
        interval = None
        if analysis == "descriptive only" and not incomplete_rows and assessable:
            confidence = 0.95
            limits = binomtest(failures, assessable).proportion_ci(
                confidence_level=confidence, method="exact")
            interval = {"low": limits.low, "high": limits.high, "confidence_level": confidence}
        return {
            "capture_failure_fraction": failures / assessable if assessable else None,
            "capture_failure_interval": interval,
        }

    # `native_call_count` counts the native record's tool calls (mcp_adapter/capture_validation.py), not model calls: a run whose
    # model answered without calling a tool has a count of 0. The archive verifier writes the count for every ordinary pass.
    tool_calls = {row["row_id"]: (verdicts[row["row_id"]].get("capture") or {}).get("native_call_count")
                  for row in ordinary if row["outcome"] == "capture-pass"}
    if uncounted := [row_id for row_id, count in tool_calls.items() if count is None]:
        raise ValueError(f"no tool-call count in the verification of {', '.join(uncounted)}")
    zero_call_passes = sum(count == 0 for count in tool_calls.values())
    by_task = {}
    for task in sorted({row["task_id"] for row in ordinary}):
        subset = [row for row in ordinary if row["task_id"] == task]
        task_counts = Counter(row["outcome"] for row in subset)
        task_assessable = task_counts["capture-pass"] + task_counts["capture-fail"]
        by_task[task] = {
            **task_counts,
            "assessable_originals": task_assessable,
            **interval_fields(task_counts),
        }
    by_agent = {}
    for agent in sorted({row["agent"] for row in ordinary}):
        subset = [row for row in ordinary if row["agent"] == agent]
        agent_counts = Counter(row["outcome"] for row in subset)
        agent_assessable = agent_counts["capture-pass"] + agent_counts["capture-fail"]
        by_agent[agent] = {
            **agent_counts,
            "assessable_originals": agent_assessable,
            **interval_fields(agent_counts),
        }
    by_configuration = []
    if descriptive:
        configurations = {}
        for row in ordinary:
            key = row["agent"], row["model"], row.get("effort")
            configurations.setdefault(key, Counter())[row["outcome"]] += 1
        for (agent, model, effort), outcomes in configurations.items():
            by_configuration.append({
                "agent": agent, "model": model, "effort": effort,
                **outcomes,
                "total": sum(outcomes.values()),
                "assessable_originals": outcomes["capture-pass"] + outcomes["capture-fail"],
                **interval_fields(outcomes),
            })
    report = {
        "schema_version": "capture-campaign-descriptive-v1" if descriptive else "capture-campaign-report-v1",
        **({"analysis": analysis, "source_commit": next(iter(source_commits))} if descriptive else {}),
        "complete": not incomplete_rows,
        "incomplete_rows": incomplete_rows,
        "plan": str(args.plan),
        "rows": rows,
        "ordinary": {
            **counts,
            "total": len(ordinary),
            "assessable_originals": assessable,
            **interval_fields(counts),
            **({} if descriptive else {"alpha": family["alpha"]}),
            "capture_pass_zero_tool_calls": zero_call_passes,
        },
        "controls": Counter(row["outcome"] for row in rows if row["kind"] == "control"),
        "by_task": by_task,
        "by_agent": by_agent,
        **({"by_configuration": by_configuration} if descriptive else {}),
        "verification_files": [str(path) for path in args.verification],
        "nonlaunch_files": [str(path) for path in args.nonlaunch],
    }
    write_json_atomically(args.output, report)
    print(json.dumps({
        "complete": report["complete"],
        "incomplete_rows": incomplete_rows,
        "ordinary": report["ordinary"],
        "controls": report["controls"],
    }))
    return 1 if incomplete_rows else 0


if __name__ == "__main__":
    raise SystemExit(main())
