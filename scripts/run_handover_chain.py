#!/usr/bin/env python3
"""Run a chain of tasks in which each agent gets the files that the agent before it returned.

A chain is a folder with a chain.json and one folder for each step. chain.json names the steps in their order and, for
each, the returned files that go on to the next step (hands_on) and the files that the step finds just as the first step
found them (starts_with). The latter do not go through a run: the testbed replaces each line of a returned .jsonl file
that is no valid JSON, and the raw files of a task can have such lines on purpose. A step folder holds the instruction,
the task.toml, the verifier (tests/) and, in work/, the files that the step has of its own. Each step is a run of the
testbed of its own, with its own trace. A chain can be a version of another: its chain.json then names that chain with
"based_on", and its folder holds only the files that are new or different.

    run_handover_chain.py run --chain FOLDER --agent mini-swe-agent --model MODEL --output NEW_FOLDER
    run_handover_chain.py planned --plan PLAN.json --chain-id C001 --output NEW_FOLDER
    run_handover_chain.py check --output FOLDER

The output folder keeps the runs of one chain together. Its chain.json gives for each step the run, the SHA-256 of
every file that the run received and returned, and the run that the received files come from, so that one can go from
the last run back to the first. The check compares this record with the files that the runs kept.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tomllib
from uuid import uuid4

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

TESTBED = PROJECT / "runtimes" / "trace_testbed"
AGENTS = TESTBED / "chains" / "agents"
WORK = PurePosixPath("/work")
Launch = Callable[[Path, Path, str, str, "str | None", "str | None"], Awaitable[str]]


class ChainStopped(Exception):
    """A run ended without a file that the next step needs, or could not be launched."""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files_below(root: Path, names: list[str]) -> dict[str, Path]:
    """The files at or below these paths of the container, by their path there. A link is never followed."""
    found = {}
    for name in names:
        start = root / PurePosixPath(name).relative_to("/")
        for path in [start, *sorted(start.rglob("*"))] if start.is_dir() else [start]:
            inside = [path, *path.parents][: len(path.relative_to(root).parts)]
            if path.is_file() and not any(part.is_symlink() for part in inside):
                found["/" + path.relative_to(root).as_posix()] = path
    return found


def replaced_lines(path: Path) -> int:
    """How many lines of a returned file the testbed has replaced by a record of their size and digest."""
    count = 0
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith('{"withheld": '):
            try:
                count += json.loads(line).keys() == {"withheld", "bytes", "sha256"}
            except json.JSONDecodeError:
                pass
    return count


def returned_files(run: Path, step_folder: Path) -> dict[str, Path]:
    """The files that a run returned, out of the artifacts that its task declares."""
    declared = tomllib.loads((step_folder / "task.toml").read_text())["artifacts"]
    trials = [path for path in (run / "harbor").iterdir() if path.is_dir()]
    if len(trials) != 1:
        raise ChainStopped(f"run {run.name} has {len(trials)} trials instead of one")
    return files_below(trials[0] / "artifacts", declared)


def settings_of(chain: Path) -> tuple[list[dict], list[Path]]:
    """The steps of a chain and the folders that make it up: the chain it is based on, if any, and then itself."""
    settings = json.loads((chain / "chain.json").read_text())
    if "based_on" not in settings:
        return settings["steps"], [chain]
    steps, folders = settings_of(chain.parent / settings["based_on"])
    return steps, [*folders, chain]


def compose_step(chain: Path, step: str, agent: str, received: dict[str, Path], target: Path) -> Path:
    """Write the task of one step: its own files, those it received, and the container for this agent."""
    environment = target / "environment"
    shutil.copytree(AGENTS / agent, environment, ignore=shutil.ignore_patterns("mcp-servers.toml"))
    if agent == "claude-code":
        shutil.copytree(TESTBED / "claude-code-agent", environment / "claude-code-agent")
    else:
        shutil.copy(TESTBED / "requirements-agent.txt", environment)
    for folder in settings_of(chain)[1]:
        if (folder / step).is_dir():
            shutil.copytree(folder / step, target, dirs_exist_ok=True)
    work = environment / "work"
    if (target / "work").is_dir():
        (target / "work").rename(work)
    work.mkdir(exist_ok=True)
    servers = AGENTS / agent / "mcp-servers.toml"
    if servers.is_file():
        with (target / "task.toml").open("a") as settings:
            settings.write("\n" + servers.read_text())
    for name, path in received.items():
        place = work / PurePosixPath(name).relative_to(WORK)
        if place.exists():
            raise ChainStopped(f"step {step} already has a file {name}")
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, place)
    return target


async def launch_in_testbed(catalogue: Path, runs: Path, step: str, model: str, effort: str | None,
                            run_id: str | None = None) -> str:
    """One ordinary launch, with the composed task as the only one in the catalogue."""
    from mcp_adapter.runtime import Runtime
    os.environ.update({"RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs)})
    run_id = run_id or "mcp-" + uuid4().hex
    await Runtime.from_env().launch_task(step, model, run_id=run_id, effort=effort)
    return run_id


async def run_chain(chain: Path, agent: str, model: str, effort: str | None, output: Path,
                    launch: Launch = launch_in_testbed, chain_id: str | None = None,
                    run_ids: dict[str, str] | None = None) -> dict:
    """Run every step once, one after the other. Nothing is repeated: a chain that cannot go on is recorded as stopped.

    run_ids gives the name of each step's run if a plan has fixed it beforehand.
    """
    output.mkdir(parents=True)
    record = {"chain_id": chain_id, "chain": chain.name, "agent": agent, "model": model, "effort": effort,
              "region": os.environ.get("AWS_REGION"),
              "started_at": now(), "finished": False, "stopped_because": None, "steps": []}

    def save() -> None:
        (output / "chain.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")

    save()
    received: dict[str, Path] = {}
    first = before = None
    try:
        for entry in settings_of(chain)[0]:
            step, catalogue = entry["step"], output / "catalogues" / entry["step"]
            started_with = files_below(first, entry.get("starts_with", [])) if first else {}
            composed = compose_step(chain, step, agent, received | started_with, catalogue / step)
            first = first or composed / "environment"
            started = now()
            try:
                run_id = await launch(catalogue, output / "runs", step, model, effort, (run_ids or {}).get(step))
            except Exception as error:
                raise ChainStopped(f"step {step} could not be run: {error}") from error
            run = output / "runs" / run_id
            launched = json.loads((run / "launch.json").read_text())
            returned = returned_files(run, catalogue / step)
            record["steps"].append({
                "step": step, "run_id": run_id, "started_at": started, "ended_at": now(),
                "received_from": before, "received": {name: digest(path) for name, path in received.items()},
                "started_with": {name: digest(path) for name, path in started_with.items()},
                "returned": {name: digest(path) for name, path in returned.items()},
                "lines_replaced_by_the_testbed": {name: count for name, path in returned.items()
                                                  if (count := replaced_lines(path))},
                **{key: launched.get(key) for key in ("outcome", "failure_cause", "verifier_reward", "verifier_output")},
            })
            save()
            for name in entry["hands_on"]:
                if not any(path == name or path.startswith(name + "/") for path in returned):
                    raise ChainStopped(f"step {step} did not return {name}, which the next step needs")
            received = {path: file for path, file in returned.items()
                        if any(path == name or path.startswith(name + "/") for name in entry["hands_on"])}
            before = run_id
        record["finished"] = True
    except ChainStopped as reason:
        record["stopped_because"] = str(reason)
        raise
    finally:
        record["ended_at"] = now()
        save()
    return record


async def run_planned(plan: Path, chain_id: str, output: Path, launch: Launch = launch_in_testbed) -> dict:
    """Run one chain of a plan, with the version, the model and the names of the runs that the plan gives it."""
    (row,) = [row for row in json.loads(plan.read_text())["rows"] if row["chain_id"] == chain_id]
    if os.environ.get("AWS_REGION") != row["region"]:
        raise ValueError(f"the plan gives {chain_id} the region {row['region']}, and AWS_REGION is {os.environ.get('AWS_REGION')}")
    return await run_chain(TESTBED / "chains" / row["chain"], row["agent"], row["model"], row["effort"], output,
                           launch, chain_id, row["run_ids"])


def check_chain(output: Path) -> list[str]:
    """Every difference between the record of a chain and the files that its runs kept."""
    problems = []

    def compare(step: str, what: str, recorded: dict[str, str], kept: dict[str, Path]) -> None:
        for name, value in recorded.items():
            if name not in kept:
                problems.append(f"{step}: {what} {name} is gone")
            elif digest(kept[name]) != value:
                problems.append(f"{step}: {what} {name} differs from the record")

    record = json.loads((output / "chain.json").read_text())
    folders = settings_of(TESTBED / "chains" / record["chain"])[1]
    first = before = None
    for entry in record["steps"]:
        step, run = entry["step"], output / "runs" / entry["run_id"]
        task = run / "source" / "task" / step
        start = {f"{WORK}/{path.relative_to(task / 'environment' / 'work').as_posix()}": path
                 for path in (task / "environment" / "work").rglob("*") if path.is_file()}
        first = first or {name: digest(path) for name, path in start.items()}
        compare(step, "received file", entry["received"], start)
        compare(step, "file from the start", entry.get("started_with", {}), start)
        for name, value in entry.get("started_with", {}).items():
            if first.get(name) != value:
                problems.append(f"{step}: file from the start {name} is not the one that the first run found")
        returned = returned_files(run, task)
        compare(step, "returned file", entry["returned"], returned)
        # Files that a step finds because its task brings them, such as the page and train.py, stand in no list of the record.
        own = {f"{WORK}/{path.relative_to(folder / step / 'work').as_posix()}"
               for folder in folders for path in (folder / step / "work").rglob("*") if path.is_file()}
        named = {**entry["received"], **entry.get("started_with", {})}
        problems += [f"{step}: found file {name} is not in the record" for name in sorted(start.keys() - named.keys() - own)]
        problems += [f"{step}: returned file {name} is not in the record" for name in sorted(returned.keys() - entry["returned"].keys())]
        if entry["received_from"] != (before and before["run_id"]):
            problems.append(f"{step}: the files are not recorded as coming from the run before")
        for name, value in entry["received"].items():
            if before is None or before["returned"].get(name) != value:
                problems.append(f"{step}: received file {name} is not the one that the run before returned")
        before = entry
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--chain", type=Path, required=True)
    run.add_argument("--agent", choices=("mini-swe-agent", "claude-code"), required=True)
    run.add_argument("--model", required=True)
    run.add_argument("--effort")
    run.add_argument("--output", type=Path, required=True)
    planned = commands.add_parser("planned")
    planned.add_argument("--plan", type=Path, required=True)
    planned.add_argument("--chain-id", required=True)
    planned.add_argument("--output", type=Path, required=True)
    commands.add_parser("check").add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "check":
        record = json.loads((args.output / "chain.json").read_text())
        if not record["steps"]:
            print("no handover checked: the chain has no finished step yet")
            return 1
        number, problems = len(record["steps"]) - 1, check_chain(args.output.resolve())
        checked = f"{number} handover{'' if number == 1 else 's'} checked"
        print(checked + ("" if record["finished"] else ", the chain is not finished") + ": "
              + ("\n".join(problems) or "the record and the kept files agree"))
        return 1 if problems else 0
    output = args.output.resolve()
    try:
        record = asyncio.run(run_planned(args.plan.resolve(), args.chain_id, output) if args.command == "planned"
                             else run_chain(args.chain.resolve(), args.agent, args.model, args.effort, output))
    except ChainStopped as reason:
        print(f"stopped: {reason}", file=sys.stderr)
        return 1
    print(record["steps"][-1]["verifier_output"].strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
