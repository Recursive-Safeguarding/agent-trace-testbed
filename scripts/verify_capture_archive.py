#!/usr/bin/env python3
"""Verify one returned capture archive against the registered plan and retained bytes.

checked pytest JUnit, Harbor TrialResult/TrialPaths, MCP 2.3.0 response types,
DeepDiff 9.1.0 and the existing source inventory; doesn't fit because those
components do not supply this campaign's archive-layout, plan-binding,
original/retained/fresh response comparison and verdict rules.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import io
import json
from pathlib import Path
import os
import runpy
import shutil
import subprocess
import sys
import tarfile
import zlib
from xml.etree import ElementTree

from mcp import Client
from mcp.types import CallToolResult
from harbor.models.trial.result import TrialResult
from harbor.models.trial.paths import TrialPaths

PROJECT = Path(__file__).resolve().parents[1]
# A script receives scripts/, not the repository root, on sys.path.
sys.path.insert(0, str(PROJECT))

from mcp_adapter.capture_census import strict_loads
from mcp_adapter.capture_identity import completed_archive_mismatch
from mcp_adapter.capture_plan import RowIntentRecord, configuration_text, read_registered_rows
from mcp_adapter.capture_validation import validate_capture
from mcp_adapter.json_files import write_json_atomically
from mcp_adapter.live_control_scenarios import scenario_failures
from mcp_adapter.recording import recorded_stdio
from mcp_adapter.retrieval_validation import json_differences, validate_retrieval
from mcp_adapter.run_evidence import _exception_leaves, format_completed_launch
from mcp_adapter.source_snapshot import SNAPSHOT_LOCKS, SNAPSHOT_PACKAGES


PACKAGER = PROJECT / "scripts" / "package_live_controls.py"

# GNU timeout(1): 124 means the guard timed out; 137 means SIGKILL followed --kill-after.
GUARD_TIMEOUT_STATUS = 124
GUARD_KILL_STATUS = 137


def load_junit_reader():
    return runpy.run_path(str(PACKAGER))["executed_test_passed"]


def checkout_commit(checkout: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def validate_checkout(checkout: Path, plan: Path) -> None:
    """Keep the plan and expected producer bytes in their own clean checkout."""
    if not plan.resolve().is_relative_to(checkout.resolve()):
        raise ValueError("the plan is outside the source checkout")
    changed = subprocess.run(
        ["git", "-C", str(checkout), "status", "--porcelain", "--untracked-files=no"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if changed:
        raise ValueError("the source checkout has uncommitted changes")


def extract_archive(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as bundle:
        bundle.extractall(destination, filter="data")


def one_run(root: Path, run_id: str) -> Path | None:
    candidates = [
        path
        for relative in ("runs", "evidence/failure-control/captures", "evidence/produced-runs")
        for path in (root / relative).glob("mcp-*")
        if path.is_dir()
    ]
    if not candidates:
        return None
    if len(candidates) != 1 or candidates[0].name != run_id:
        raise ValueError(f"archive holds {len(candidates)} runs, not the registered {run_id}")
    return candidates[0]


async def fresh_retrieval(row: dict, run: Path, output: Path) -> dict:
    os.environ["RS_MCP_TASKS_PARENT"] = str(PROJECT / "runtimes" / "trace_testbed" / "task")
    os.environ["RS_MCP_RUNS_ROOT"] = str(run.parent)
    os.environ["RS_MCP_COST_LIMIT_USD"] = "1.00"
    os.environ.pop("AWS_BEARER_TOKEN_BEDROCK", None)
    transcript = output / "fresh-mcp-stdio.jsonl"
    responses = {}

    def record(name, payload):
        responses[name] = payload
        (output / f"fresh-{name}.json").write_text(json.dumps(payload, indent=2) + "\n")

    async with Client(recorded_stdio(PROJECT, transcript, output / "fresh-server.stderr.log",
                                     trial="archive-verification"), cache=None) as client:
        result = await validate_retrieval(
            client, run_id=row["run_id"], run_dir=run, record=record)
    result["responses"] = responses
    return result


def original_mcp_responses(root: Path, row: dict) -> dict:
    """Read the driver's own get_trace and score_trace responses for this run."""
    responses = {}
    scenario = row.get("scenario")
    agent = row.get("agent")
    if scenario == "runtime-limit":
        directory = "evidence-step-limit" if agent == "mini-swe-agent" else "evidence-claude-turn-limit"
    elif scenario == "unavailable-model" and agent == "claude-code":
        directory = "evidence-claude-invalid-model"
    else:
        directory = "evidence"
    for transcript in sorted((root / directory).glob("*.jsonl")):
        requests = {}
        for line in transcript.read_text().splitlines():
            frame = strict_loads(line)
            message = frame.get("message") or {}
            params = message.get("params") or {}
            arguments = params.get("arguments") or {}
            if (frame.get("direction") == "client_to_server_sent"
                    and message.get("method") == "tools/call"
                    and params.get("name") in {"get_trace", "score_trace"}
                    and arguments.get("run_id") == row["run_id"]):
                requests[message.get("id")] = params["name"]
            elif frame.get("direction") == "server_to_client" and message.get("id") in requests:
                name = requests[message["id"]]
                if name in responses:
                    raise ValueError(f"multiple original {name} responses for {row['run_id']}")
                responses[name] = CallToolResult.model_validate(message["result"])
    record_path = root / "evidence" / "failure-control" / "get_trace.response.json"
    if "get_trace" not in responses and record_path.is_file():
        request_path = record_path.with_name("get_trace.request.json")
        request = strict_loads(request_path.read_text()) if request_path.is_file() else {}
        if (request.get("arguments") or {}).get("run_id") != row["run_id"]:
            raise ValueError("the original get_trace request names another run")
        responses["get_trace"] = CallToolResult.model_validate(strict_loads(record_path.read_bytes()))
    retrieval_path = root / "evidence" / "retrieval.json"
    if retrieval_path.is_file():
        record = strict_loads(retrieval_path.read_text())
        if record.get("captured_run_id") != row["run_id"]:
            raise ValueError("the original retrieval record names another run")
        for name, payload in record.get("responses", {}).items():
            if name in responses:
                raise ValueError(f"multiple original {name} responses for {row['run_id']}")
            responses[name] = CallToolResult.model_validate(payload)
    interruption_path = root / "evidence" / "interruption.json"
    if "get_trace" not in responses and interruption_path.is_file():
        interruption = strict_loads(interruption_path.read_text())
        if interruption.get("client_supplied_run_id") == row["run_id"] and interruption.get("get_trace_response"):
            responses["get_trace"] = CallToolResult.model_validate(interruption["get_trace_response"])
    return responses


def response_content(response: CallToolResult) -> dict:
    """The compared response payload: the complete result minus the transport
    metadata (campaigns/capture/PROTOCOL.md, "Row admission and evidence")."""
    payload = response.model_dump(mode="json", by_alias=True)
    payload.pop("_meta", None)
    return payload


def original_retrieval_differences(root: Path, row: dict, retrieval: dict) -> dict:
    originals = original_mcp_responses(root, row)
    fresh = retrieval["responses"]
    required = ["get_trace"]
    if row.get("scenario") != "verifier-failure" and not (
            row.get("scenario") == "cancellation" and row["agent"] == "mini-swe-agent"):
        required.append("score_trace")
    missing = [name for name in required if name not in originals]
    if missing:
        return {"missing_original_responses": missing}
    differences = {}
    run = one_run(root, row["run_id"])
    for name in required:
        original = originals[name]
        fresh_response = CallToolResult.model_validate(fresh[name])
        if not original.is_error:
            retained = strict_loads((run / ("trajectory.json" if name == "get_trace" else "score.json")).read_bytes())
            differences[f"original_{name}_vs_retained"] = json_differences(
                retained, original.structured_content)
        differences[f"original_{name}_vs_fresh"] = json_differences(
            response_content(original), response_content(fresh_response))
    return differences


def launch_failure_reason(launch_error: object) -> str:
    """One line naming what failed in a launch that wrote no launch.json.

    launch_task writes launch_error.json when it raises (mcp_adapter/runtime.py:347-354): its message
    names the exception that Harbor recorded, such as a failed image pull or agent installation.
    """
    if not isinstance(launch_error, dict):
        return "launch record missing: the run holds neither launch.json nor launch_error.json"
    message = launch_error.get("message")
    lines = str(message).splitlines() if message else []
    return f"launch failed: {lines[0] if lines else launch_error.get('error_type') or 'launch_error.json names no error'}"


def junit_failure_text(report: bytes, test: str, row_id: str) -> str:
    """What the registered case recorded when it failed or errored: its message, with the failed checks that the
    driver's assertion names.

    checked scripts/package_live_controls.py executed_test_passed (the existing ElementTree reader); doesn't
    fit because it returns a bool, and point 8 asks the reason to name the failed checks."""
    for case in ElementTree.fromstring(report).iter("testcase"):
        if case.get("name") == f"{test}[{row_id}]":
            for tag in ("failure", "error"):
                found = case.find(tag)
                if found is not None:
                    return " ".join(str(found.get("message") or found.text or tag).split())[:400]
    return "the case recorded no failure text"


def harbor_launch_mismatches(run: Path, launch: dict, *, fields: tuple[str, ...], source: str) -> list[str]:
    trials = [TrialPaths(path) for path in (run / "harbor").glob("*") if path.is_dir()]
    if len(trials) != 1:
        return [f"Harbor has {len(trials)} trials, not one"]
    trial = TrialResult.model_validate(strict_loads(trials[0].result_path.read_bytes()))
    expected = format_completed_launch(
        run_id=launch["run_id"], task_id=trial.task_name,
        model=trial.config.agent.model_name, trial=trial,
        artifacts=launch.get("artifacts") or {},
        missing_artifacts=launch.get("missing_artifacts") or [],
        verifier_output=launch.get("verifier_output"),
    )
    return [
        f"Harbor records {field} {expected[field]!r}, {source} has {launch.get(field)!r}"
        for field in fields
        if launch.get(field) != expected[field]
    ]


def configuration_record_issue(record: object, path: Path, expected: dict, required: tuple[str, ...]) -> str | None:
    """Check retained fields before treating a mismatch as evidence."""
    if not isinstance(record, dict):
        return f"{path}: expected a configuration object"
    for field in ("run_id", "task_id", "model", "agent"):
        if field not in record and field not in required:
            continue
        try:
            value = configuration_text(record.get(field))
        except ValueError:
            return f"{path}: {field} is missing or malformed"
        if field in expected and value != expected[field]:
            return f"{path}: {field} expected {expected[field]!r}, found {value!r}"
    return None


def fresh_response_diagnostics(output: Path) -> dict:
    responses = {}
    for name in ("get_trace", "score_trace"):
        path = output / f"fresh-{name}.json"
        if path.is_file():
            try:
                responses[name] = strict_loads(path.read_text())
            except Exception as error:
                responses[name] = {"read_error": f"{type(error).__name__}: {error}"}
    return responses


def committed_files(checkout: Path, commit: str, paths: tuple[str, ...]) -> dict[str, bytes]:
    """Read implementation and task bytes from F's Git objects, not the working tree."""
    archived = subprocess.run(
        ["git", "-C", str(checkout), "archive", "--format=tar", commit, "--", *paths],
        check=True, capture_output=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archived)) as bundle:
        return {
            member.name: bundle.extractfile(member).read()
            for member in bundle.getmembers()
            if member.isfile() and "__pycache__" not in Path(member.name).parts
        }


def retained_digest(run: Path, relative: str) -> str:
    path = run / "source" / relative
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"retained source file is missing or linked: {relative}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def producer_identity_result(run: Path, checkout: Path, commit: str, row: dict) -> tuple[str | None, list[str], dict]:
    """Bind the retained producer and its bytes to F, accounting for task transformations."""
    identity_path = run / "source_identity.json"
    if not identity_path.is_file():
        return "capture-fail", ["the retained producer source_identity.json is missing"], {}
    identity = strict_loads(identity_path.read_text())
    repository = identity.get("repository") or {}
    if repository.get("commit") != commit:
        return "capture-fail", [
            f"producer source_identity commit {repository.get('commit')!r} is not F {commit!r}"], {}
    expected_implementation = committed_files(checkout, commit, (*SNAPSHOT_PACKAGES, *SNAPSHOT_LOCKS))
    expected = {f"implementation/{name}": hashlib.sha256(data).hexdigest()
                for name, data in expected_implementation.items()}
    recorded = identity.get("sha256") or {}
    implementation = {name: digest for name, digest in recorded.items()
                      if name.startswith("implementation/")}
    failures = []
    if implementation != expected:
        missing = sorted(set(expected) - set(implementation))
        extra = sorted(set(implementation) - set(expected))
        failures.append(f"producer implementation inventory differs: missing {missing}, extra {extra}")
    for name, digest in expected.items():
        if implementation.get(name) != digest:
            failures.append(f"producer source_identity digest differs for {name}")
        if retained_digest(run, name) != digest:
            failures.append(f"retained implementation bytes differ for {name}")
    implementation_root = run / "source" / "implementation"
    actual_implementation = {path.relative_to(run / "source").as_posix()
                             for path in implementation_root.rglob("*") if path.is_file() or path.is_symlink()}
    if implementation_root.is_symlink() or actual_implementation != set(implementation):
        # The retained folder is compared with the recorded inventory both
        # ways, as the task folder is below; a file that the recorded inventory does not list is not part of the snapshot.
        failures.append("retained implementation files differ from the recorded inventory")
    transformation = row.get("transformation", "none")
    task_prefix = f"task/{row['task_id']}/"
    task = {name: digest for name, digest in recorded.items() if name.startswith("task/")}
    if not task or any(not name.startswith(task_prefix) for name in task):
        failures.append(f"retained task inventory is not exactly {task_prefix}")
    task_root = run / "source" / "task"
    actual_task = {path.relative_to(run / "source").as_posix()
                   for path in task_root.rglob("*") if path.is_file() or path.is_symlink()}
    if task_root.is_symlink() or actual_task != set(task):
        failures.append("retained task files differ from the recorded inventory")
    for name, digest in task.items():
        if retained_digest(run, name) != digest:
            failures.append(f"retained task bytes differ for {name}")
    if transformation == "none" and repository.get("clean") is not True:
        failures.append("an untransformed task does not have repository.clean true")
    committed_prefix = f"runtimes/trace_testbed/task/{row['task_id']}/"
    committed_task = committed_files(checkout, commit, (committed_prefix.removesuffix("/"),))
    expected_task_bytes = {
        f"{task_prefix}{name.removeprefix(committed_prefix)}": data
        for name, data in committed_task.items()
    }
    # checked Git archive and hashlib; doesn't fit because neither applies the registered driver interventions.
    if transformation == "existing missing-dependency verifier mutation":
        name = f"{task_prefix}tests/test.sh"
        lines = expected_task_bytes[name].decode().splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith('mkdir -p "$__reward_dir"'))
        lines.insert(index + 1, "python -c 'import trace_testbed_failure_control_missing_verifier_dependency' || exit $?")
        expected_task_bytes[name] = ("\n".join(lines) + "\n").encode()
    elif transformation == "existing malformed-compose intervention":
        name = f"{task_prefix}environment/docker-compose.yaml"
        expected_task_bytes[name] += b"not-a-compose-file: [\n"
    elif transformation not in {"none", "existing step or turn limit", "nonexistent model id"}:
        failures.append(f"unknown task transformation {transformation!r}")
    expected_task = {name: hashlib.sha256(data).hexdigest() for name, data in expected_task_bytes.items()}
    if task != expected_task:
        failures.append("the retained task differs from F and the permitted transformation")
    record = {
        "commit": commit, "task_transformation": transformation,
        "repository_clean": repository.get("clean"),
        "implementation_files": len(expected),
    }
    if failures:
        return "capture-fail", failures, record
    return None, [], record


def verdict_for(row: dict, root: Path, output: Path, *, fresh_deadline: float,
                checkout: Path, source_commit: str, region: str) -> dict:
    try:
        run = one_run(root, row["run_id"])
    except ValueError as error:
        return {"outcome": "capture-fail", "reason": str(error)}
    launch = None
    if run is not None and (run / "launch.json").is_file():
        try:
            launch = strict_loads((run / "launch.json").read_text())
        except Exception as error:
            return {"outcome": "capture-fail", "reason": f"launch.json: {type(error).__name__}: {error}"}
        if not isinstance(launch, dict):
            return {"outcome": "capture-fail", "reason": "launch.json is not a configuration object"}
    launch_error = None
    if run is not None and (run / "launch_error.json").is_file():
        try:
            launch_error = strict_loads((run / "launch_error.json").read_text())
        except Exception as error:
            return {"outcome": "capture-fail", "reason": f"launch_error.json: {type(error).__name__}: {error}"}
        if not isinstance(launch_error, dict):
            return {"outcome": "capture-fail", "reason": "launch_error.json is not a configuration object"}

    if launch is not None:
        issue = configuration_record_issue(launch, run / "launch.json", row,
                                           ("run_id", "task_id", "model", "agent"))
        if issue:
            return {"outcome": "capture-fail", "reason": issue}
    if launch_error is not None:
        required = ("run_id", "task_id", "model") if row.get("scenario") == "cancellation" else ("run_id",)
        issue = configuration_record_issue(launch_error, run / "launch_error.json", row, required)
        if issue:
            return {"outcome": "capture-fail", "reason": issue}

    producer_record = {}
    if run is not None:
        outcome, failures, producer_record = producer_identity_result(run, checkout, source_commit, row)
        if failures:
            return {"outcome": outcome, "reason": failures, "producer_identity": producer_record}

    if launch is None and run is None:
        # An archive that holds no run is a capture failure, whatever
        # else it holds (a nonlaunch.json too). A row that has an archive or an intent is capture-pass or capture-fail;
        # not-started comes only from the external nonlaunch record for a row that was never dispatched.
        return {"outcome": "capture-fail", "reason": "the archive holds no run directory", "run_dir": None}

    scenario = row.get("scenario")
    if scenario in {"cancellation", "failed-launch-retrieval"}:
        if launch is not None:
            return {"outcome": "capture-fail", "reason": f"{scenario} has a completed launch record"}
        if launch_error is None:
            return {"outcome": "capture-fail", "reason": f"{scenario} has no launch_error.json"}
        error_run_id = launch_error.get("run_id")
        if error_run_id != row["run_id"]:
            return {"outcome": "capture-fail",
                    "reason": ("launch_error run_id record is absent" if error_run_id is None
                               else "launch_error run_id differs from the plan")}
        if scenario == "cancellation":
            try:
                capture = validate_capture(run)
            except Exception as error:
                return {"outcome": "capture-fail",
                        "reason": f"trajectory.json or native capture: {type(error).__name__}: {error}"}
            if capture["agent"] != row["agent"]:
                return {"outcome": "capture-fail", "reason": "native capture used another agent"}
        else:
            capture = None
        try:
            trace = strict_loads((run / "trajectory.json").read_text()) if (run / "trajectory.json").is_file() else None
            score = strict_loads((run / "score.json").read_text()) if (run / "score.json").is_file() else None
        except Exception as error:
            return {"outcome": "capture-fail", "reason": f"trajectory.json or score.json: {type(error).__name__}: {error}",
                    "capture": capture}
        failures = scenario_failures(
            scenario, row["agent"], launch_error, trace, score,
            run_dir=run, evidence_dir=root / "evidence")
        if failures:
            return {"outcome": "capture-fail", "reason": failures, "capture": capture}
    else:
        if launch is None:
            # A launched row is never excluded. A launch
            # failure, an environment-start or image-pull failure, an agent-setup failure and a failure
            # before the trial starts are all counted, and the reason names what failed.
            return {"outcome": "capture-fail", "reason": launch_failure_reason(launch_error), "run_dir": str(run)}
        mismatches = harbor_launch_mismatches(
            run, launch, fields=("task_id", "model", "agent", "outcome", "verifier_reward",
                                 "failure_cause", "reward_valid"), source="launch.json")
        if mismatches:
            return {"outcome": "capture-fail", "reason": "; ".join(mismatches)}
        try:
            capture = validate_capture(run)
        except Exception as error:
            return {"outcome": "capture-fail", "reason": f"trajectory.json or native capture: {type(error).__name__}: {error}"}
        if capture["agent"] != row["agent"]:
            return {"outcome": "capture-fail", "reason": "native capture used another agent"}
        if scenario:
            try:
                trace = strict_loads((run / "trajectory.json").read_text()) if (run / "trajectory.json").is_file() else None
                score = strict_loads((run / "score.json").read_text()) if (run / "score.json").is_file() else None
            except Exception as error:
                return {"outcome": "capture-fail", "reason": f"trajectory.json or score.json: {type(error).__name__}: {error}",
                        "capture": capture}
            failures = scenario_failures(scenario, row["agent"], launch, trace, score,
                                        run_dir=run, evidence_dir=root / "evidence")
            if failures:
                return {"outcome": "capture-fail", "reason": failures, "capture": capture}

    try:
        retrieval = asyncio.run(asyncio.wait_for(fresh_retrieval(row, run, output), timeout=fresh_deadline))
    except TimeoutError:
        return {"outcome": "capture-fail", "reason": f"fresh retrieval deadline of {fresh_deadline} seconds exceeded",
                "capture": capture}
    recorded = retrieval.get("responses") or {}
    for name in ("get_trace", "score_trace"):
        if name not in recorded:
            return {"outcome": "capture-fail",
                    "reason": f"the fresh retrieval did not record a {name} response",
                    "capture": capture}
    original_differences = original_retrieval_differences(root, row, retrieval)
    if scenario == "failed-launch-retrieval":
        if retrieval["passed"]:
            return {"outcome": "capture-fail", "reason": "a failed launch returned invented retrieval content",
                    "original_retrieval": original_differences, "capture": capture}
        for name in ("get_trace", "score_trace"):
            if not CallToolResult.model_validate(retrieval["responses"][name]).is_error:
                return {"outcome": "capture-fail", "reason": f"failed launch {name} did not refuse",
                        "original_retrieval": original_differences, "capture": capture}
    elif not retrieval["passed"]:
        return {"outcome": "capture-fail", "reason": retrieval["reason"],
                "retrieval": retrieval["differences"], "responses": retrieval.get("responses"), "capture": capture}
    if any(original_differences.values()):
        return {"outcome": "capture-fail", "reason": "original MCP response differs",
                "original_retrieval": original_differences,
                "retrieval": retrieval["differences"], "capture": capture}
    # An archive passes only when every file is on the closed list and every leaf
    # that names its commit, task, agent, model, run, trial or session is classified, the checked ones equal to the
    # plan's values (mcp_adapter/capture_identity.py); a control's partial run (a cancelled
    # launch, a failed launch that refused retrieval) is censused with the records its kind writes.
    # A leaf on neither list that names only the row's own facts decides nothing; the census lists it
    # here, beside the verdict, with its record, path and tokens.
    diagnostics: list[str] = []
    mismatch = completed_archive_mismatch(root, run, row, source_commit=source_commit, checkout=checkout,
                                          diagnostics=diagnostics, region=region)
    if mismatch is not None:
        return {"outcome": "capture-fail", "reason": mismatch, "capture": capture, "census_diagnostics": diagnostics}
    return {"outcome": "capture-pass", "reason": None, "capture": capture,
            "retrieval": retrieval["differences"], "original_retrieval": original_differences,
            "producer_identity": producer_record, "census_diagnostics": diagnostics}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--row", required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--intent", type=Path, help="operator's row-intent file")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, default=PROJECT,
                        help="producer checkout for the retained archive; defaults to the verifier's checkout")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    selection = read_registered_rows(args.plan, row_id=args.row)
    plan = selection.document
    row = selection.rows[0]
    validate_checkout(args.checkout, args.plan)
    if checkout_commit(args.checkout) != args.source_commit:
        raise ValueError("the actual checkout does not match the required source commit")
    intent = None
    if args.intent is not None:
        if args.intent.is_symlink() or not args.intent.is_file():
            raise ValueError("intent must be a regular file")
        intent = RowIntentRecord.model_validate_json(args.intent.read_bytes())
        if intent.row_id != row["row_id"]:
            raise ValueError("intent row_id differs from the registered row")
        if intent.registered_commit != args.source_commit:
            raise ValueError("intent registered_commit differs from --source-commit")
    with args.archive.open("rb") as archive_stream:
        digest = hashlib.file_digest(archive_stream, "sha256").hexdigest()

    def finish(result, junit=None):
        if isinstance(result.get("reason"), str):
            archive_prefix = str(args.output / "archive") + os.sep
            result = {**result, "reason": " ".join(result["reason"].replace(
                archive_prefix, "archive/").splitlines())}
        verdict = {
            "row_id": row["row_id"], "source_commit": args.source_commit,
            "plan_sha256": selection.sha256,
            "archive_sha256": digest, **result, "junit_passed": junit,
            "continue": result["outcome"] != "capture-fail",
        }
        write_json_atomically(args.output / "verification.json", verdict)
        print(json.dumps(verdict))
        return 0 if verdict["outcome"] == "capture-pass" else 1

    def record_state(name, expected):
        """Whether one packed evidence record is absent, foreign or matching."""
        record = args.output / "archive" / name
        if record.is_symlink() or not record.is_file():
            return "absent", None
        try:
            value = configuration_text(record.read_text())
        except (UnicodeError, ValueError):
            return "absent", None
        if name == "source_commit" and (
                len(value) != len(str(expected))
                or any(char not in "0123456789abcdef" for char in value.lower())):
            return "absent", None
        return ("matching" if value == str(expected) else "different"), value

    if digest != args.expected_sha256:
        # Bytes that are not the ones the operator recorded at packing are
        # a counted failure with a receipt, not an exception that leaves the row without a verdict.
        return finish({"outcome": "capture-fail",
                       "reason": f"archive SHA-256 is {digest}, not {args.expected_sha256}"})
    try:
        extract_archive(args.archive, args.output / "archive")
    except (EOFError, gzip.BadGzipFile, tarfile.TarError, ValueError, zlib.error):
        return finish({"outcome": "capture-fail",
                       "reason": "archive contains an unsafe or unreadable member"})
    # PROTOCOL.md:55's four dimensions are F, the planned task, agent and model. A record
    # that differs on one of them, an absent record and any other foreign record are all
    # capture failures that keep the row in the table (PROTOCOL.md:53, 60): no archive
    # record excludes a row, and no launched row is excluded at all.
    record_expectations = (("source_commit", args.source_commit),
                           ("task_id", row["task_id"]),
                           ("agent", row["agent"]),
                           ("model", row["model"]),
                           ("plan_sha256", selection.sha256),
                           ("run_id", row["run_id"]),
                           ("replicate", row["replicate"]),
                           ("cost_limit_usd", plan["settings"]["cost_limit_usd"]),
                           ("region", plan["settings"]["region"]))
    if "effort" in row:
        record_expectations += (("effort", row["effort"]),)
    try:
        records = {name: record_state(name, expected) for name, expected in record_expectations}
    except Exception as error:
        diagnostics = _exception_leaves(error)
        return finish({
            "outcome": "capture-fail",
            "reason": "cannot read archive evidence metadata: " + "; ".join(
                f"{leaf['type']}: {leaf['message']}" for leaf in diagnostics),
            "diagnostics": diagnostics,
        })
    configuration = ("source_commit", "task_id", "agent", "model")
    states = {name: state for name, (state, _) in records.items()}
    changed_configuration = next(
        (name for name in configuration if states[name] == "different"), None)
    missing_record = next(
        (name for name, _ in record_expectations if states[name] == "absent"), None)
    foreign_record = next(
        (name for name, _ in record_expectations
         if states[name] == "different" and name not in configuration), None)
    foreign_binding = next((name for name in ("plan_sha256", "run_id", "replicate")
                            if states[name] != "matching"), None)
    intent_run = None
    intent_run_error = None
    intent_status_complete = False
    if intent is not None:
        try:
            intent_run = one_run(args.output / "archive", row["run_id"])
        except ValueError as error:
            intent_run_error = str(error)
        try:
            status_path = args.output / "archive" / "pytest.exit"
            intent_status_complete = (not status_path.is_symlink()
                                      and int(status_path.read_text().strip()) in {0, 1})
        except (OSError, UnicodeError, ValueError):
            intent_status_complete = False
    if foreign_binding is not None:
        result = {"outcome": "capture-fail",
                  "reason": f"archive {foreign_binding} is missing, malformed or differs from the plan"}
    elif changed_configuration is not None:
        # The operator launches every row from the plan on the registered clone, so a row whose
        # record names another F, task, agent or model is a failure of the system as operated or of
        # its evidence. It counts.
        expected = dict(record_expectations)[changed_configuration]
        result = {"outcome": "capture-fail",
                  "reason": f"archive/{changed_configuration}: expected {expected!r}, "
                            f"found {records[changed_configuration][1]!r}"}
    elif missing_record is not None:
        result = {"outcome": "capture-fail",
                  "reason": f"archive {missing_record} record is absent or unparseable"}
    elif intent is not None and (
            intent_run is None or intent_run_error is not None or not intent_status_complete):
        result = {"outcome": "capture-fail",
                  "reason": "row intent exists and dispatch evidence is missing"}
    elif foreign_record is not None:
        result = {"outcome": "capture-fail",
                  "reason": f"archive {foreign_record} differs from the plan"}
    else:
        status_record = args.output / "archive" / "pytest.exit"
        status_linked = status_record.is_symlink()
        status_missing = status_linked or not status_record.is_file()
        driver_status = -1
        status_error = None
        if not status_missing:
            try:
                driver_status = int(status_record.read_text().strip())
            except Exception as error:
                status_error = error
        refusal_record = args.output / "archive" / "refused"
        refusal_kind = None
        if refusal_record.exists():
            try:
                refusal_kind = refusal_record.read_text().strip()
            except (OSError, UnicodeError):
                refusal_kind = ""
        try:
            run_state = ("dispatched run exists" if one_run(args.output / "archive", row["run_id"]) is not None
                         else "no run directory was retained")
        except ValueError as error:
            run_state = f"a dispatched run exists but its identity does not match the registered run: {error}"
        if refusal_kind is not None:
            if refusal_kind in {"token-material", "unsafe-output"}:
                reason = f"row output was refused: {refusal_kind}"
            else:
                reason = "row output refusal has an invalid kind"
            result = {"outcome": "capture-fail", "reason": reason}
        elif status_linked:
            result = {"outcome": "capture-fail", "reason": "pytest.exit is a symbolic link"}
        elif status_error is not None:
            diagnostics = _exception_leaves(status_error)
            return finish({"outcome": "capture-fail",
                           "reason": "cannot read pytest.exit: " + "; ".join(
                               f"{leaf['type']}: {leaf['message']}" for leaf in diagnostics),
                           "diagnostics": diagnostics})
        elif driver_status in {GUARD_TIMEOUT_STATUS, GUARD_KILL_STATUS}:
            result = {"outcome": "capture-fail",
                      "reason": f"outer guard status {driver_status}; {run_state}"}
        elif status_missing:
            result = {"outcome": "capture-fail", "reason": "pytest.exit is missing; dispatch cannot be excluded"}
        elif not status_missing and driver_status not in {0, 1}:
            result = {"outcome": "capture-fail",
                      "reason": f"driver exited with status {driver_status}; {run_state}"}
        else:
            try:
                result = verdict_for(row, args.output / "archive", args.output,
                                     fresh_deadline=plan["settings"]["fresh_retrieval_deadline_seconds"],
                                     checkout=args.checkout, source_commit=args.source_commit,
                                     region=plan["settings"]["region"])
            except Exception as error:
                diagnostics = _exception_leaves(error)
                result = {
                    "outcome": "capture-fail",
                    "reason": "ordinary verifier exception: " + "; ".join(
                        f"{leaf['type']}: {leaf['message']}" for leaf in diagnostics),
                    "diagnostics": diagnostics,
                    "responses": fresh_response_diagnostics(args.output),
                }

    junit = None
    junit_path = args.output / "archive" / "junit.xml"
    if junit_path.is_file():
        try:
            junit = load_junit_reader()(junit_path.read_bytes(), row["driver"]["node"], row["row_id"])
        except Exception as error:
            junit = False
            if result["outcome"] == "capture-pass":
                diagnostics = _exception_leaves(error)
                result = {**result, "outcome": "capture-fail",
                          "reason": "cannot judge the registered JUnit case: " + "; ".join(
                              f"{leaf['type']}: {leaf['message']}" for leaf in diagnostics),
                          "diagnostics": diagnostics}
    if result["outcome"] == "capture-pass":
        # Capture-pass also needs the registered JUnit case to
        # pass with pytest exit status 0. Every check that the driver's case asserts (catalogue, run_identified,
        # retrieval_exact, official_schema, native_parity, score_parity, source_snapshot and source_unchanged,
        # tests/test_live_repeated_launches.py) is a property of capture, and the driver asserts no task reward,
        # so a failed case never means only that the agent failed its task.
        status = int((args.output / "archive" / "pytest.exit").read_text().strip())
        if not junit_path.is_file():
            result = {**result, "outcome": "capture-fail",
                      "reason": "junit.xml is missing, so the registered JUnit case is not judged"}
        elif junit is not True:
            result = {**result, "outcome": "capture-fail",
                      "reason": f"the registered JUnit case failed (pytest.exit {status}): "
                                + junit_failure_text(junit_path.read_bytes(), row["driver"]["node"], row["row_id"])}
        elif status != 0:
            result = {**result, "outcome": "capture-fail",
                      "reason": f"pytest.exit is {status}, though the registered JUnit case passed"}
    return finish(result, junit)


if __name__ == "__main__":
    raise SystemExit(main())
